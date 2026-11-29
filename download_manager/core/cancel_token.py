from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass, field

from ..exceptions import CancelledError


@dataclass
class CancelToken:
    """Thread-safe cancellation token usable from sync and async code."""

    _event: threading.Event = field(default_factory=threading.Event)
    _async_event: asyncio.Event = field(default_factory=asyncio.Event)

    def cancel(self) -> None:
        self._event.set()
        self._async_event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    async def wait_async(self) -> None:
        await self._async_event.wait()

    def wait_sync(self, timeout: float | None = None) -> bool:
        return self._event.wait(timeout)

    def throw_if_cancelled(self) -> None:
        if self.is_cancelled:
            raise CancelledError("Operation cancelled")
