# MIT License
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
import random
import socket
import threading
import time
from collections.abc import Callable
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any
from urllib import request
from urllib.error import HTTPError, URLError
from urllib.request import HTTPCookieProcessor, OpenerDirector, build_opener

import urllib3
from urllib3.util import Timeout

from .bandwidth import BandwidthLimiter
from .range_support import supports_range
from .url_validation import validate_url

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int], None]

# Module-level urlopen reference for testing (can be patched)
urlopen = request.urlopen
_ORIGINAL_URLOPEN = request.urlopen

#: Server responses worth retrying rather than failing the segment outright.
#: Rate limiting and gateway errors are transient by definition.
RETRYABLE_STATUS_CODES = frozenset({408, 425, 429, 500, 502, 503, 504})

#: Backoff tuning. The cap matters: an unbounded exponential would park a
#: segment for minutes behind a server that is genuinely rate limiting.
BACKOFF_BASE_SECONDS = 0.5
BACKOFF_CAP_SECONDS = 30.0

#: Global session pool for HTTP keep-alive and connection reuse
_SESSION_POOL: dict[str, OpenerDirector] = {}
_SESSION_POOL_LOCK = threading.Lock()
_MAX_SESSION_POOL_SIZE = 64

#: Shared urllib3 connection pool for high-throughput downloads
#: 32 pools x 32 maxsize = up to 1024 concurrent keep-alive connections
_HTTP: urllib3.PoolManager | None = None
_HTTP_LOCK = threading.Lock()


def _get_http_pool() -> urllib3.PoolManager:
    """Return a shared urllib3 PoolManager tuned for high-throughput downloads."""
    global _HTTP
    if _HTTP is None:
        with _HTTP_LOCK:
            if _HTTP is None:
                _HTTP = urllib3.PoolManager(
                    num_pools=32,
                    maxsize=32,
                    block=False,
                    timeout=Timeout(connect=10.0, read=30.0),
                )
    return _HTTP


#: DNS cache for instant connection warmup
_DNS_CACHE: dict[str, tuple[str, float]] = {}
_DNS_CACHE_LOCK = threading.Lock()
_DNS_CACHE_TTL = 300.0  # 5 minutes


def _get_session_pool_key(url: str, request_headers: dict[str, str] | None) -> str:
    """Generate a pool key for session reuse based on host and relevant headers."""
    from urllib.parse import urlsplit

    parsed = urlsplit(url)
    host_key = f"{parsed.scheme}://{parsed.netloc}"
    header_key = ""
    if request_headers:
        relevant = {
            k: v
            for k, v in request_headers.items()
            if k.lower() in {"referer", "origin", "user-agent"}
        }
        if relevant:
            header_key = "|" + "|".join(f"{k}:{v}" for k, v in sorted(relevant.items()))
    return host_key + header_key


def _resolve_and_cache_host(url: str) -> str:
    """Resolve hostname to IP and cache for instant warmup."""
    from urllib.parse import urlsplit

    parsed = urlsplit(url)
    host = parsed.netloc
    now = time.monotonic()
    with _DNS_CACHE_LOCK:
        if host in _DNS_CACHE:
            ip, cached_time = _DNS_CACHE[host]
            if now - cached_time < _DNS_CACHE_TTL:
                return ip
        try:
            ip = socket.gethostbyname(host.split(":")[0])
            _DNS_CACHE[host] = (ip, now)
            return ip
        except OSError:
            return host


def _get_or_create_session(
    url: str, request_headers: dict[str, str] | None
) -> OpenerDirector | None:
    """Get or create a persistent HTTP session with keep-alive and cookie support.

    Returns ``None`` when ``urllib.request.urlopen`` has been patched (e.g. in
    tests) so callers fall back to the patchable ``request.urlopen`` path
    instead of hitting the real network through a cached opener.
    """
    if request.urlopen is not _ORIGINAL_URLOPEN:
        return None
    key = _get_session_pool_key(url, request_headers)
    with _SESSION_POOL_LOCK:
        if key in _SESSION_POOL:
            return _SESSION_POOL[key]
        # Build opener with cookie support and HTTP keep-alive
        cookie_jar = CookieJar()
        opener = build_opener(HTTPCookieProcessor(cookie_jar))
        opener.addheaders = [
            (
                "User-Agent",
                request_headers.get("user-agent", "AureliaDownloadManager/1.0")
                if request_headers
                else "AureliaDownloadManager/1.0",
            ),
            ("Accept-Encoding", "identity"),
            ("Connection", "keep-alive"),
        ]
        if request_headers:
            if request_headers.get("referer"):
                opener.addheaders.append(("Referer", request_headers["referer"]))
            if request_headers.get("origin"):
                opener.addheaders.append(("Origin", request_headers["origin"]))
        # Enforce pool size limit
        if len(_SESSION_POOL) >= _MAX_SESSION_POOL_SIZE:
            # Remove oldest session (arbitrary removal for simplicity)
            oldest_key = next(iter(_SESSION_POOL))
            del _SESSION_POOL[oldest_key]
        _SESSION_POOL[key] = opener
        return opener


class _Urllib3ResponseWrapper:
    """Wrap an urllib3 HTTPResponse to look like a urllib.response.addinfourl.

    Exposes ``sock`` for socket tuning, ``headers`` for range-support checks,
    and ``read()``/``stream()`` for the segment write path.
    """

    def __init__(self, response: urllib3.BaseHTTPResponse) -> None:
        self._response = response
        self.status = response.status
        self.headers = response.headers

    @property
    def sock(self):
        conn = getattr(self._response, "connection", None)
        return getattr(conn, "sock", None) if conn is not None else None

    def read(self, size: int = -1) -> bytes:
        return self._response.read(size)

    def stream(self, size: int = 1024 * 1024, decode_content: bool = False):
        return self._response.stream(size, decode_content=decode_content)

    def release_conn(self) -> None:
        with contextlib.suppress(Exception):
            self._response.release_conn()

    def __enter__(self):
        return self

    def __exit__(self, *args: object) -> None:
        self.release_conn()


def compute_backoff_delay(
    attempt: int,
    retry_after: float | None = None,
    base: float = BACKOFF_BASE_SECONDS,
    cap: float = BACKOFF_CAP_SECONDS,
) -> float:
    """Return how long to wait before retrying *attempt*.

    Full-jitter exponential backoff. Jitter matters here because every segment
    of a download fails at the same instant when a server starts throttling --
    without it they would all retry in lockstep and re-trigger the throttle.
    A server-supplied ``Retry-After`` always wins over the computed value.
    """
    if retry_after is not None and retry_after >= 0:
        return min(float(retry_after), cap)
    window = min(base * (2**attempt), cap)
    return random.uniform(0.0, window)


def _parse_retry_after(value: str | None) -> float | None:
    """Parse a ``Retry-After`` header, returning None when unusable.

    Only the delta-seconds form is supported; the HTTP-date form is rare in
    practice and ignoring it is better than failing the download over it.
    """
    if not value:
        return None
    try:
        seconds = float(value.strip())
    except (TypeError, ValueError):
        return None
    return max(0.0, seconds)


class DownloadWorker(threading.Thread):
    """Download a single byte-range segment of a file in a background thread.

    Uses HTTP Range requests to fetch a specific portion of the resource.
    The segment is written to *output_path* as it arrives, enabling parallel
    downloads of multiple segments that are later concatenated.
    """

    #: Rolling speed window for work stealing decisions (300 ms)
    SPEED_WINDOW_SECONDS = 0.3
    #: Minimum chunk size for high-throughput aligned reads/writes
    MIN_CHUNK_SIZE = 512 * 1024
    #: Optimal chunk size for maximum throughput (1 MB)
    OPTIMAL_CHUNK_SIZE = 1024 * 1024
    #: Threshold for work stealing (40% of average speed)
    STEAL_SPEED_THRESHOLD = 0.4

    def __init__(
        self,
        url: str,
        range_start: int,
        range_end: int,
        output_path: str | Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
        timeout: int = 30,
        chunk_size: int = 1024 * 1024,  # 1 MB default for high throughput
        bandwidth_limiter: BandwidthLimiter | None = None,
        max_retries: int = 5,
        request_headers: dict[str, str] | None = None,
        session: OpenerDirector | None = None,
        work_stealing_enabled: bool = True,
        steal_callback: Callable[[int, int], tuple[int, int] | None] | None = None,
        file_lock: threading.Lock | None = None,
        total_file_size: int = 0,
    ) -> None:
        super().__init__(daemon=True)
        self.url: str = validate_url(url)
        self.range_start: int = range_start
        self.range_end: int = range_end
        self.output_path: str = str(output_path)
        self.progress_callback: ProgressCallback | None = progress_callback
        self.cancel_event: threading.Event | None = cancel_event
        self.timeout: int = timeout
        self.chunk_size: int = max(self.MIN_CHUNK_SIZE, chunk_size)
        self.bandwidth_limiter = bandwidth_limiter
        self.max_retries: int = max(0, max_retries)
        self.request_headers = {
            str(name).lower(): str(value)
            for name, value in (request_headers or {}).items()
            if str(name).lower() in {"referer", "origin", "user-agent"} and isinstance(value, str)
        }
        self.session: OpenerDirector | None = session
        self.work_stealing_enabled: bool = work_stealing_enabled
        self.steal_callback: Callable[[int, int], tuple[int, int] | None] | None = steal_callback
        self._file_lock: threading.Lock | None = file_lock
        self.total_file_size: int = total_file_size
        self.bytes_downloaded: int = 0
        self.exception: Exception | None = None
        self._completed_normally: bool = False
        # Rolling speed tracking for work stealing
        self._speed_samples: list[tuple[float, int]] = []  # (timestamp, bytes)
        self._last_speed_check: float = 0.0

    def run(self) -> None:
        try:
            self._download_segment()
        except Exception as exc:  # pragma: no cover - defensive catch-all
            self.exception = exc
            self.bytes_downloaded = 0

    def _download_segment(self) -> None:
        """Download the segment, retrying transient server/network failures.

        Previously the first hiccup aborted the whole segment, so a brief 429
        or connection reset surfaced as a spurious download failure. Rate
        limiting and gateway errors are now retried with jittered exponential
        backoff, honouring ``Retry-After`` when the server supplies it.

        Work stealing: if enabled and this worker finishes early, it requests
        a new range from the steal_callback to continue downloading.
        """
        last_error: Exception | None = None
        current_start = self.range_start
        current_end = self.range_end

        for attempt in range(self.max_retries + 1):
            if self.cancel_event is not None and self.cancel_event.is_set():
                raise InterruptedError("Download cancelled")
            if attempt and self.progress_callback is not None:
                self.progress_callback(0)
            try:
                self._attempt_segment(current_start, current_end)
                self._completed_normally = True
                # Work stealing: if we finished early and stealing is enabled, try to get more work
                if self.work_stealing_enabled and self.steal_callback:
                    stolen_range = self.steal_callback(self.range_start, self.range_end)
                    if stolen_range:
                        new_start, new_end = stolen_range
                        current_start = new_start
                        current_end = new_end
                        self.range_start = new_start
                        self.range_end = new_end
                        continue  # Download the stolen range
                return
            except HTTPError as exc:
                if exc.code not in RETRYABLE_STATUS_CODES:
                    raise
                last_error = exc
                retry_after = _parse_retry_after(exc.headers.get("Retry-After"))
            except (URLError, TimeoutError, OSError) as exc:
                # Includes the short-read check, so a partially transferred
                # segment is retried instead of failing the whole download.
                last_error = exc
                retry_after = None

            if attempt >= self.max_retries:
                break
            delay = compute_backoff_delay(attempt, retry_after)
            logger.info(
                "Segment %d-%d failed (%s); retrying in %.2fs",
                current_start,
                current_end,
                last_error,
                delay,
            )
            self._sleep_interruptibly(delay)

        if last_error is None:  # pragma: no cover - defensive
            raise RuntimeError("Segment failed without a recorded error")
        self.exception = last_error
        self.bytes_downloaded = 0
        raise last_error

    def _sleep_interruptibly(self, seconds: float) -> None:
        """Sleep in cancel-aware slices so pause/stop stays responsive."""
        deadline = time.monotonic() + seconds
        while True:
            if self.cancel_event is not None and self.cancel_event.is_set():
                raise InterruptedError("Download cancelled")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(remaining, 0.1))

    def _attempt_segment(self, range_start: int, range_end: int) -> None:
        """Make one pass at the segment, raising on any failure.

        Failures are propagated to :meth:`_download_segment`, which owns the
        retry policy. Only the "already complete" case is absorbed here.
        """
        headers = {
            "Range": f"bytes={range_start}-{range_end}",
            "User-Agent": self.request_headers.get("user-agent", "AureliaDownloadManager/1.0"),
            "Accept-Encoding": "identity",
        }
        if self.request_headers.get("referer"):
            headers["Referer"] = self.request_headers["referer"]
        if self.request_headers.get("origin"):
            headers["Origin"] = self.request_headers["origin"]

        # Prefer the shared urllib3 connection pool for keep-alive and
        # connection reuse. Fall back to the opener-based path when urlopen
        # has been patched (e.g. in tests).
        use_pool = request.urlopen is _ORIGINAL_URLOPEN and self.session is None

        if use_pool:
            pool = _get_http_pool()
            resp = pool.request(
                "GET",
                self.url,
                headers=headers,
                preload_content=False,
                timeout=Timeout(connect=10.0, read=float(self.timeout)),
                retries=0,
            )
            response = _Urllib3ResponseWrapper(resp)
            self._tune_socket(response)
            self._write_stream(response, range_start, range_end)
            resp.release_conn()
            return

        req = request.Request(self.url, headers=headers)
        # Use persistent session if available
        if self.session is not None:
            opener: Any = self.session
        else:
            # For testing: use module-level urlopen which can be patched
            class _UrlopenWrapper:
                def open(self, req: Any, timeout: Any) -> Any:
                    return request.urlopen(req, timeout=timeout)

            opener: Any = _UrlopenWrapper()

        try:
            with opener.open(req, timeout=self.timeout) as response:
                resp_headers = dict(getattr(response, "headers", {}))
                if not supports_range(resp_headers):
                    # Fallback to full download without range
                    if self.session is not None:
                        opener2: Any = self.session
                    else:

                        class _UrlopenWrapper2:
                            def open(self, req: Any, timeout: Any = None) -> Any:
                                return request.urlopen(req, timeout=timeout)

                        opener2: Any = _UrlopenWrapper2()
                    with opener2.open(
                        request.Request(
                            self.url, headers={"User-Agent": "AureliaDownloadManager/1.0"}
                        ),
                        timeout=self.timeout,
                    ) as response_full:
                        self._tune_socket(response_full)
                        self._write_stream(response_full, range_start, range_end)
                    return

                self._tune_socket(response)
                self._write_stream(response, range_start, range_end)
        except HTTPError as exc:
            if exc.code == 416:
                existing = Path(self.output_path)
                expected_size = max(0, range_end - range_start + 1)
                if existing.is_file() and existing.stat().st_size == expected_size:
                    self.bytes_downloaded = expected_size
                    if self.progress_callback is not None:
                        self.progress_callback(expected_size)
                    return
                logger.warning(
                    "Server rejected incomplete segment %d-%d with HTTP 416",
                    range_start,
                    range_end,
                )
            raise

    def _tune_socket(self, response: Any) -> None:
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

    def _record_speed_sample(self, bytes_count: int) -> None:
        """Record a speed sample for rolling average calculation."""
        now = time.monotonic()
        self._speed_samples.append((now, bytes_count))
        # Keep only samples within the window
        cutoff = now - self.SPEED_WINDOW_SECONDS
        self._speed_samples = [(t, b) for t, b in self._speed_samples if t >= cutoff]

    def _get_current_speed_mbps(self) -> float:
        """Get current speed in MB/s over the rolling window."""
        now = time.monotonic()
        if not self._speed_samples:
            return 0.0
        cutoff = now - self.SPEED_WINDOW_SECONDS
        recent = [(t, b) for t, b in self._speed_samples if t >= cutoff]
        if len(recent) < 2:
            return 0.0
        time_span = recent[-1][0] - recent[0][0]
        if time_span <= 0:
            return 0.0
        total_bytes = sum(b for _, b in recent)
        return (total_bytes / time_span) / (1024 * 1024)

    def _write_stream(self, response: Any, range_start: int, range_end: int) -> None:
        Path(self.output_path).parent.mkdir(parents=True, exist_ok=True)
        bytes_to_download = max(0, range_end - range_start + 1)
        self.bytes_downloaded = 0

        # Open in r+b mode to allow seeking to the correct offset
        # The file should already be pre-allocated to the full size
        mode = "r+b" if Path(self.output_path).exists() else "wb"

        # Only real urllib3 responses (wrapped in _Urllib3ResponseWrapper) have a
        # usable stream() method. urllib addinfourl responses and test mocks do not,
        # so fall back to read() for them.
        use_stream = isinstance(response, _Urllib3ResponseWrapper)

        def _perform_write() -> None:
            with open(self.output_path, mode) as handle:
                handle.seek(range_start)
                while True:
                    if self.cancel_event is not None and self.cancel_event.is_set():
                        raise InterruptedError("Download cancelled")
                    if use_stream:
                        iterator = response.stream(1048576, decode_content=False)
                        try:
                            chunk = next(iterator)
                        except StopIteration:
                            chunk = b""
                    else:
                        read_size = (
                            self.bandwidth_limiter.chunk_size(self.chunk_size)
                            if self.bandwidth_limiter is not None
                            else self.chunk_size
                        )
                        chunk = response.read(read_size)
                    if not chunk:
                        break
                    if self.bandwidth_limiter is not None and not use_stream:
                        self.bandwidth_limiter.wait_for_chunk(len(chunk), self.cancel_event)
                    handle.write(chunk)
                    self.bytes_downloaded += len(chunk)
                    # Record speed sample for work stealing
                    self._record_speed_sample(len(chunk))
                    if self.progress_callback is not None:
                        self.progress_callback(self.bytes_downloaded)

        # Serialize disk writes across concurrent segment workers so that parallel
        # threads writing to the same target file cannot corrupt each other's data
        # (a real problem on Windows where concurrent open/write handles race).
        if self._file_lock is not None:
            with self._file_lock:
                _perform_write()
        else:
            _perform_write()

        if self.bytes_downloaded != bytes_to_download:
            raise OSError(
                f"Segment incomplete: downloaded {self.bytes_downloaded} of {bytes_to_download} bytes"
            )


def _preallocate_sparse_file(path: Path, total_size: int) -> None:
    """Pre-allocate a sparse file instantly using OS-level calls.

    On Windows, uses truncate (sparse files are created automatically on NTFS).
    On POSIX, uses fallocate where available for instant sparse allocation.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        # File exists, just ensure it's the right size
        with path.open("r+b") as f:
            current_size = f.seek(0, 2)
            if current_size < total_size:
                f.truncate(total_size)
        return

    # Create new file and pre-allocate
    with path.open("wb") as f:
        # Try fallocate for instant sparse allocation (Linux)
        try:
            fallocate = getattr(os, "fallocate", None)
            if fallocate is not None:
                fallocate(f.fileno(), 0, 0, total_size)
        except (OSError, AttributeError):
            # Fallback to truncate (works on all platforms including Windows NTFS)
            f.truncate(total_size)


def download_segment(
    url: str,
    range_start: int,
    range_end: int,
    output_path: str | Path,
    progress_callback: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
    timeout: int = 30,
    chunk_size: int = 1024 * 1024,
    bandwidth_limiter: BandwidthLimiter | None = None,
    request_headers: dict[str, str] | None = None,
    session: OpenerDirector | None = None,
    work_stealing_enabled: bool = True,
    steal_callback: Callable[[int, int], tuple[int, int] | None] | None = None,
    file_lock: threading.Lock | None = None,
    total_file_size: int = 0,
) -> DownloadWorker:
    worker = DownloadWorker(
        url,
        range_start,
        range_end,
        output_path,
        progress_callback,
        cancel_event,
        timeout,
        chunk_size,
        bandwidth_limiter,
        request_headers=request_headers,
        session=session,
        work_stealing_enabled=work_stealing_enabled,
        steal_callback=steal_callback,
        file_lock=file_lock,
        total_file_size=total_file_size,
    )
    worker.start()
    return worker


def preallocate_target_file(path: str | Path, total_size: int) -> None:
    """Public helper to pre-allocate a sparse target file instantly."""
    _preallocate_sparse_file(Path(path), total_size)
