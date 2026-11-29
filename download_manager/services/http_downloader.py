from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import socket
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import aiohttp

from ..config_models import NetworkConfig
from ..core.cancel_token import CancelToken
from ..exceptions import CancelledError, DownloadError, HTTPError, NetworkError
from ..protocols import DownloadResult, HttpDownloaderProtocol

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = frozenset({408, 425, 429, 500, 502, 503, 504})
BACKOFF_BASE_SECONDS = 0.5
BACKOFF_CAP_SECONDS = 30.0
MAX_RETRIES = 5


@dataclass
class SegmentRange:
    start: int
    end: int


def build_ranges(total_size: int, num_segments: int) -> list[SegmentRange]:
    """Build initial byte ranges for segmented download."""
    if num_segments <= 1:
        return [SegmentRange(0, total_size - 1)]

    segment_size = total_size // num_segments
    ranges = []
    for i in range(num_segments):
        start = i * segment_size
        end = (i + 1) * segment_size - 1 if i < num_segments - 1 else total_size - 1
        ranges.append(SegmentRange(start, end))
    return ranges


def compute_backoff_delay(
    attempt: int,
    retry_after: float | None = None,
    base: float = BACKOFF_BASE_SECONDS,
    cap: float = BACKOFF_CAP_SECONDS,
) -> float:
    if retry_after is not None and retry_after >= 0:
        return min(float(retry_after), cap)
    window = min(base * (2**attempt), cap)
    return random.uniform(0.0, window)


def _tune_socket(sock: socket.socket) -> None:
    with contextlib.suppress(OSError):
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    with contextlib.suppress(OSError):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)


class HttpDownloader(HttpDownloaderProtocol):
    def __init__(self, config: NetworkConfig):
        self._config = config
        self._session: aiohttp.ClientSession | None = None
        self._connector: aiohttp.TCPConnector | None = None

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=self._config.timeout)
            self._connector = aiohttp.TCPConnector(
                limit=100,
                limit_per_host=32,
                ttl_dns_cache=300,
                enable_cleanup_closed=True,
                ssl=ssl.create_default_context() if self._config.verify_ssl else False,
            )
            self._session = aiohttp.ClientSession(
                timeout=timeout,
                connector=self._connector,
                headers={"User-Agent": self._config.user_agent},
            )
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
        if self._connector:
            await self._connector.close()

    async def download(
        self,
        url: str,
        destination: Path,
        progress: Callable[[int, int], None] | None = None,
        cancel: CancelToken | None = None,
        resume_from: int = 0,
        request_headers: dict[str, str] | None = None,
    ) -> DownloadResult:
        validated_url = self._validate_url(url)
        destination.parent.mkdir(parents=True, exist_ok=True)

        session = await self._ensure_session()
        headers = self._build_headers(request_headers)

        # Probe for total size and range support
        total_size, range_supported = await self._probe_server(session, validated_url, headers)

        if resume_from > 0 and destination.exists():
            existing_size = destination.stat().st_size
            resume_from = min(resume_from, existing_size)

        if total_size > 0 and resume_from >= total_size:
            logger.info("File already complete: %s", destination)
            return DownloadResult(path=destination, size=total_size, url=validated_url)

        # Determine if we should use segmented download
        remaining = max(0, total_size - resume_from) if total_size > 0 else 0
        segment_count = 1
        if range_supported and total_size > 0:
            segment_count = min(
                self._config.default_workers,
                max(1, remaining // (16 * 1024 * 1024)) if remaining > 0 else 1,
            )

        if segment_count > 1 and range_supported:
            return await self._download_segmented(
                session,
                validated_url,
                destination,
                total_size,
                segment_count,
                progress,
                cancel,
                resume_from,
                headers,
            )
        else:
            return await self._download_single_stream(
                session,
                validated_url,
                destination,
                progress,
                cancel,
                resume_from,
                headers,
            )

    async def _download_segmented(
        self,
        session: aiohttp.ClientSession,
        url: str,
        destination: Path,
        total_size: int,
        num_segments: int,
        progress: Callable[[int, int], None] | None,
        cancel: CancelToken | None,
        resume_from: int,
        headers: dict[str, str],
    ) -> DownloadResult:
        # Pre-allocate file
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("wb") as f:
            f.truncate(total_size)

        ranges = build_ranges(total_size - resume_from, num_segments)
        ranges = [SegmentRange(r.start + resume_from, r.end + resume_from) for r in ranges]

        lock = asyncio.Lock()
        segment_progress: dict[int, int] = dict.fromkeys(range(len(ranges)), 0)
        total_downloaded = resume_from
        workers_completed: set[int] = set()
        active_tasks: dict[int, asyncio.Task] = {}

        async def segment_progress_cb(index: int, downloaded: int) -> None:
            nonlocal total_downloaded
            async with lock:
                segment_progress[index] = min(
                    max(0, downloaded), ranges[index].end - ranges[index].start + 1
                )
                total_downloaded = resume_from + sum(segment_progress.values())
                if progress is not None:
                    progress(total_downloaded, total_size)

        def _segment_progress_cb(index: int, d: int) -> None:
            asyncio.create_task(segment_progress_cb(index, d))

        async def steal_work(completed_idx: int) -> SegmentRange | None:
            async with lock:
                best_idx = -1
                best_remaining = 0
                for idx, rng in enumerate(ranges):
                    if idx in workers_completed or idx not in active_tasks:
                        continue
                    start, end = rng.start, rng.end
                    prog = segment_progress[idx]
                    remaining = (end - start + 1) - prog
                    if remaining > best_remaining:
                        best_remaining = remaining
                        best_idx = idx

                if best_idx == -1 or best_remaining < 2 * 1024 * 1024:
                    return None

                stolen_range = ranges[best_idx]
                start, end = stolen_range.start, stolen_range.end
                prog = segment_progress[best_idx]
                current_pos = start + prog
                if current_pos >= end:
                    return None

                mid = (current_pos + end) // 2
                if mid <= current_pos:
                    return None

                stolen = SegmentRange(mid + 1, end)
                ranges[best_idx] = SegmentRange(start, mid)
                logger.debug(
                    "Work stolen: worker %d gave up %d-%d, new range %d-%d",
                    best_idx,
                    mid + 1,
                    end,
                    start,
                    mid,
                )
                return stolen

        async def download_segment(index: int, seg_range: SegmentRange) -> None:
            attempt = 0
            current_range = seg_range
            while attempt <= MAX_RETRIES:
                if cancel and cancel.is_cancelled:
                    raise CancelledError("Download cancelled")
                try:
                    await self._download_range(
                        session,
                        url,
                        destination,
                        current_range.start,
                        current_range.end,
                        lambda d: _segment_progress_cb(index, d),
                        cancel,
                        headers,
                    )
                    async with lock:
                        workers_completed.add(index)
                    # Work stealing
                    stolen = await steal_work(index)
                    if stolen:
                        current_range = stolen
                        continue
                    return
                except (TimeoutError, aiohttp.ClientError, OSError) as exc:
                    if (
                        isinstance(exc, aiohttp.ClientResponseError)
                        and exc.status not in RETRYABLE_STATUS_CODES
                    ):
                        raise
                    if attempt >= MAX_RETRIES:
                        raise
                    delay = compute_backoff_delay(attempt)
                    logger.info("Segment %d failed (%s); retrying in %.2fs", index, exc, delay)
                    await asyncio.sleep(delay)
                    attempt += 1

        # Start all segments
        for i, seg_range in enumerate(ranges):
            if seg_range.start > total_size:
                seg_range.start = total_size
            if seg_range.end >= total_size:
                seg_range.end = total_size - 1
            if seg_range.start > seg_range.end:
                continue
            task = asyncio.create_task(download_segment(i, seg_range))
            active_tasks[i] = task

        # Wait for all
        exceptions: list[Exception] = []
        while active_tasks:
            done, pending = await asyncio.wait(
                active_tasks.values(), return_when=asyncio.FIRST_COMPLETED
            )
            for task in done:
                for idx, t in list(active_tasks.items()):
                    if t is task:
                        del active_tasks[idx]
                        break
                try:
                    task.result()
                except Exception as exc:
                    exceptions.append(exc)
                    # Cancel remaining
                    for t in active_tasks.values():
                        t.cancel()
                    break

        if exceptions:
            destination.unlink(missing_ok=True)
            raise exceptions[0]

        return DownloadResult(path=destination, size=total_size, url=url)

    async def _download_single_stream(
        self,
        session: aiohttp.ClientSession,
        url: str,
        destination: Path,
        progress: Callable[[int, int], None] | None,
        cancel: CancelToken | None,
        resume_from: int,
        headers: dict[str, str],
    ) -> DownloadResult:
        request_headers = headers.copy()
        if resume_from > 0:
            request_headers["Range"] = f"bytes={resume_from}-"

        mode = "ab" if resume_from > 0 and destination.exists() else "wb"
        downloaded = resume_from
        total_size = 0

        for attempt in range(MAX_RETRIES + 1):
            if cancel and cancel.is_cancelled:
                raise CancelledError("Download cancelled")
            try:
                async with session.get(url, headers=request_headers) as resp:
                    if resp.status == 416 and resume_from > 0:
                        # Range not satisfiable - file might be complete
                        actual_size = destination.stat().st_size if destination.exists() else 0
                        return DownloadResult(path=destination, size=actual_size, url=url)

                    resp.raise_for_status()
                    total_size = int(resp.headers.get("Content-Length", 0)) or total_size
                    if total_size == 0 and "Content-Range" in resp.headers:
                        total_size = int(resp.headers["Content-Range"].split("/")[-1])

                    content_disposition = resp.headers.get("Content-Disposition")
                    if content_disposition and mode == "wb":
                        # Could extract filename here
                        pass

                    with destination.open(mode) as f:
                        if mode == "ab":
                            f.seek(0, 2)  # Seek to end
                        async for chunk in resp.content.iter_chunked(self._config.chunk_size):
                            if cancel and cancel.is_cancelled:
                                raise CancelledError("Download cancelled")
                            f.write(chunk)
                            downloaded += len(chunk)
                if progress is not None:
                    progress(downloaded, max(total_size, downloaded))
                break
            except (TimeoutError, aiohttp.ClientError, OSError) as exc:
                if (
                    isinstance(exc, aiohttp.ClientResponseError)
                    and exc.status not in RETRYABLE_STATUS_CODES
                ):
                    raise HTTPError(str(exc), url, exc.status, cause=exc) from exc
                if attempt >= MAX_RETRIES:
                    raise NetworkError(str(exc), url, cause=exc) from exc
                delay = compute_backoff_delay(attempt)
                logger.info("Download failed (%s); retrying in %.2fs", exc, delay)
                await asyncio.sleep(delay)

        return DownloadResult(path=destination, size=downloaded, url=url)

    async def _download_range(
        self,
        session: aiohttp.ClientSession,
        url: str,
        destination: Path,
        start: int,
        end: int,
        progress: Callable[[int], None],
        cancel: CancelToken | None,
        headers: dict[str, str],
    ) -> int:
        range_headers = headers.copy()
        range_headers["Range"] = f"bytes={start}-{end}"

        async with session.get(url, headers=range_headers) as resp:
            if resp.status == 416:
                # Range not satisfiable - check if already complete
                expected = end - start + 1
                if destination.exists() and destination.stat().st_size >= end:
                    if progress is not None:
                        progress(expected)
                    return expected
                raise HTTPError("Range not satisfiable", url, 416)

            resp.raise_for_status()

            bytes_downloaded = 0
            bytes_to_download = end - start + 1
            with destination.open("r+b") as f:
                f.seek(start)
                async for chunk in resp.content.iter_chunked(self._config.chunk_size):
                    if cancel and cancel.is_cancelled:
                        raise CancelledError("Download cancelled")
                    f.write(chunk)
                    bytes_downloaded += len(chunk)
                    progress(bytes_downloaded)

            if bytes_downloaded != bytes_to_download:
                raise DownloadError(
                    f"Segment incomplete: {bytes_downloaded}/{bytes_to_download}",
                    url,
                )
            return bytes_downloaded

    async def _probe_server(
        self, session: aiohttp.ClientSession, url: str, headers: dict[str, str]
    ) -> tuple[int, bool]:
        try:
            probe_headers = headers.copy()
            probe_headers["Accept-Encoding"] = "identity"
            async with session.head(url, headers=probe_headers) as resp:
                total = 0
                if "Content-Length" in resp.headers:
                    total = int(resp.headers["Content-Length"])
                elif "Content-Range" in resp.headers:
                    total = int(resp.headers["Content-Range"].split("/")[-1])
                range_supported = resp.headers.get("Accept-Ranges", "").lower() == "bytes"
                return total, range_supported
        except Exception:
            return 0, False

    def _build_headers(self, request_headers: dict[str, str] | None) -> dict[str, str]:
        headers = {
            "User-Agent": self._config.user_agent,
            "Accept-Encoding": "identity",
        }
        if request_headers:
            for key in ("referer", "origin", "user-agent"):
                if key in request_headers:
                    headers[key.capitalize()] = request_headers[key]
        headers.update(self._config.custom_headers)
        return headers

    def _validate_url(self, url: str) -> str:
        from ..url_validation import validate_url

        return validate_url(url)
