from __future__ import annotations

import threading
import time


class BandwidthLimiter:
    """Schedule chunks to keep one download within a byte-per-second limit."""

    def __init__(self, bytes_per_second: int = 0) -> None:
        if bytes_per_second < 0:
            raise ValueError("Bandwidth limit cannot be negative.")
        self.bytes_per_second = bytes_per_second
        self._next_available = 0.0
        self._lock = threading.Lock()

    def chunk_size(self, maximum: int) -> int:
        """Keep capped reads near one tenth of a second to limit burst size."""
        if self.bytes_per_second <= 0:
            return maximum
        return max(1, min(maximum, self.bytes_per_second // 10))

    def wait_for_chunk(self, byte_count: int, cancel_event: threading.Event | None = None) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Download cancelled")
        if self.bytes_per_second <= 0 or byte_count <= 0:
            return

        with self._lock:
            now = time.monotonic()
            start_at = max(now, self._next_available)
            self._next_available = start_at + byte_count / self.bytes_per_second

        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Download cancelled")
            remaining = start_at - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(remaining, 0.1))
