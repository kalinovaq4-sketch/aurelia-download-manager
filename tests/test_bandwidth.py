import threading
import time
import unittest
from unittest.mock import patch

from download_manager.bandwidth import BandwidthLimiter


class BandwidthLimiterTests(unittest.TestCase):
    def test_unlimited_mode_does_not_schedule_waits(self):
        limiter = BandwidthLimiter()

        with patch("download_manager.bandwidth.time.sleep") as sleep:
            limiter.wait_for_chunk(1024)

        self.assertEqual(limiter.chunk_size(8192), 8192)
        sleep.assert_not_called()

    def test_reserves_chunk_starts_at_the_configured_rate(self):
        limiter = BandwidthLimiter(bytes_per_second=100)
        started = time.monotonic()

        limiter.wait_for_chunk(10)
        limiter.wait_for_chunk(10)

        self.assertEqual(limiter.chunk_size(1024), 10)
        self.assertGreaterEqual(time.monotonic() - started, 0.08)

    def test_cancellation_interrupts_a_waiting_chunk(self):
        limiter = BandwidthLimiter(bytes_per_second=10)
        cancel_event = threading.Event()
        cancel_event.set()

        with self.assertRaises(InterruptedError):
            limiter.wait_for_chunk(1, cancel_event)

    def test_negative_limit_is_rejected(self):
        with self.assertRaises(ValueError):
            BandwidthLimiter(bytes_per_second=-1)


if __name__ == "__main__":
    unittest.main()
