import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx

from download_manager.http_client import DomainRateLimiter, HTTPClient, HTTPClientPool


class HTTPClientTests(unittest.TestCase):
    def _client(self, handler, cookie_jar_path):
        client = HTTPClient(
            chunk_size=3,
            cookie_jar_path=cookie_jar_path,
            custom_headers="X-Configured: yes",
        )
        client._client = httpx.Client(transport=httpx.MockTransport(handler))
        return client

    def test_head_and_get_apply_headers_and_ranges(self):
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(200, content=b"data", request=request)

        with tempfile.TemporaryDirectory() as directory:
            client = self._client(handler, Path(directory) / "cookies.sqlite")
            client.head("https://example.com/file", {"X-Extra": "head"})
            client.get(
                "https://example.com/file",
                range_start=4,
                range_end=9,
                extra_headers={"X-Configured": "yes"},
            )
            client.get("https://example.com/file", range_start=10)
            client.close()

        self.assertEqual(requests[0].method, "HEAD")
        self.assertEqual(requests[0].headers["X-Extra"], "head")
        self.assertEqual(requests[1].headers["Range"], "bytes=4-9")
        self.assertEqual(requests[2].headers["Range"], "bytes=10-")
        self.assertEqual(requests[1].headers["X-Configured"], "yes")

    def test_download_file_reports_progress_and_saves_cookies(self):
        body = b"download payload"

        def handler(request):
            return httpx.Response(
                200,
                headers={"Content-Length": str(len(body))},
                content=body,
                request=request,
            )

        with tempfile.TemporaryDirectory() as directory:
            cookie_path = Path(directory) / "cookies.sqlite"
            client = self._client(handler, cookie_path)
            client._client.cookies.set("session", "value", domain="example.com", path="/")
            target = Path(directory) / "nested" / "file.bin"
            progress = []

            downloaded = client.download_file(
                "https://example.com/file.bin",
                target,
                progress_callback=lambda current, total: progress.append((current, total)),
            )
            downloaded_content = target.read_bytes()
            client.close()

            with closing(sqlite3.connect(cookie_path)) as connection:
                cookie = connection.execute(
                    "SELECT name, value FROM cookies WHERE domain = ?", ("example.com",)
                ).fetchone()

        self.assertEqual(downloaded, len(body))
        self.assertEqual(downloaded_content, body)
        self.assertEqual(progress[-1], (len(body), len(body)))
        self.assertEqual(cookie, ("session", "value"))

    def test_download_file_appends_range_and_honors_cancellation(self):
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(
                206, headers={"Content-Length": "3"}, content=b"def", request=request
            )

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "file.bin"
            target.write_bytes(b"abc")
            client = self._client(handler, Path(directory) / "cookies.sqlite")

            downloaded = client.download_file(
                "https://example.com/file.bin", target, range_start=3, range_end=5
            )
            self.assertEqual(downloaded, 6)
            self.assertEqual(target.read_bytes(), b"abcdef")
            self.assertEqual(requests[0].headers["Range"], "bytes=3-5")

            cancel_event = threading.Event()
            cancel_event.set()
            with self.assertRaises(InterruptedError):
                client.download_file(
                    "https://example.com/file.bin", target, cancel_event=cancel_event
                )
            client.close()

    def test_domain_rate_limiter_waits_and_removes_limits(self):
        limiter = DomainRateLimiter()
        limiter.set_limit("Example.com", 10)

        with (
            patch("download_manager.http_client.time.monotonic", side_effect=[1.0, 1.0, 1.1]),
            patch("download_manager.http_client.time.sleep") as sleep,
        ):
            limiter.wait_if_needed("example.COM", 1)

        sleep.assert_called_once()
        limiter.set_limit("example.com", 0)
        limiter.wait_if_needed("example.com", 1)

    def test_pool_reuses_clients_and_closes_everything(self):
        pool = HTTPClientPool(
            max_clients=1,
            cookie_jar_path=Path(tempfile.gettempdir()) / "aurelia-test-cookie.sqlite",
        )
        first = pool.acquire()
        second = pool.acquire()
        self.assertIsNot(first, second)

        pool.release(first)
        self.assertIs(pool.acquire(), first)
        pool.close_all()
        self.assertEqual(pool._clients, [])


if __name__ == "__main__":
    unittest.main()
