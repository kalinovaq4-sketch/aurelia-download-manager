from __future__ import annotations

import asyncio
import logging
import ssl
from collections.abc import Callable
from pathlib import Path

import aiohttp

from ..config_models import NetworkConfig
from ..core.cancel_token import CancelToken
from ..exceptions import CancelledError, HTTPError, NetworkError
from ..protocols import DownloadResult

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = frozenset({408, 425, 429, 500, 502, 503, 504})
BACKOFF_BASE_SECONDS = 0.5
BACKOFF_CAP_SECONDS = 30.0
MAX_RETRIES = 5


def compute_backoff_delay(
    attempt: int,
    retry_after: float | None = None,
    base: float = BACKOFF_BASE_SECONDS,
    cap: float = BACKOFF_CAP_SECONDS,
) -> float:
    import random

    if retry_after is not None and retry_after >= 0:
        return min(float(retry_after), cap)
    window = min(base * (2**attempt), cap)
    return random.uniform(0.0, window)


class AsyncHttpClient:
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
        # This is a simplified implementation - the full version would be in HttpDownloader service
        session = await self._ensure_session()
        headers = {"User-Agent": self._config.user_agent, "Accept-Encoding": "identity"}
        if request_headers:
            for k in ("referer", "origin", "user-agent"):
                if k in request_headers:
                    headers[k.capitalize()] = request_headers[k]
        headers.update(self._config.custom_headers)

        if resume_from > 0:
            headers["Range"] = f"bytes={resume_from}-"

        mode = "ab" if resume_from > 0 and destination.exists() else "wb"
        downloaded = resume_from

        for attempt in range(MAX_RETRIES + 1):
            if cancel and cancel.is_cancelled:
                raise CancelledError("Download cancelled")
            try:
                async with session.get(url, headers=headers) as resp:
                    if resp.status == 416 and resume_from > 0:
                        actual_size = destination.stat().st_size if destination.exists() else 0
                        return DownloadResult(path=destination, size=actual_size, url=url)

                    if resp.status in RETRYABLE_STATUS_CODES:
                        raise aiohttp.ClientResponseError(
                            resp.request_info,
                            resp.history,
                            status=resp.status,
                            message=f"HTTP {resp.status}",
                        )

                    resp.raise_for_status()
                    total_size = int(resp.headers.get("Content-Length", 0))
                    if total_size == 0 and "Content-Range" in resp.headers:
                        total_size = int(resp.headers["Content-Range"].split("/")[-1])

                    with destination.open(mode) as f:
                        if mode == "ab":
                            f.seek(0, 2)
                        async for chunk in resp.content.iter_chunked(self._config.chunk_size):
                            if cancel and cancel.is_cancelled:
                                raise CancelledError("Download cancelled")
                            f.write(chunk)
                            downloaded += len(chunk)
                            if progress:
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
