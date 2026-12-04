import json
import threading
import unittest
from typing import Any
from unittest.mock import patch
from urllib import request
from urllib.error import HTTPError

from download_manager.browser_bridge import BrowserCaptureServer

TEST_TOKEN = "test-token-123"


class BrowserCaptureServerTests(unittest.TestCase):
    def test_capture_state_endpoint_persists_activation_watermark(self):
        bridge = BrowserCaptureServer(lambda *args, **kwargs: None, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            with patch("download_manager.capture_registry.CaptureRegistry") as registry_cls:
                registry = registry_cls.return_value
                registry.set_capture_enabled.return_value = 1763769600
                payload = json.dumps({"enabled": True, "capture_enabled_at": 1763769600}).encode(
                    "utf-8"
                )
                with request.urlopen(
                    request.Request(
                        f"http://127.0.0.1:{port}/capture/state",
                        data=payload,
                        headers={
                            "Content-Type": "application/json",
                            "X-Aurelia-Token": TEST_TOKEN,
                            "Origin": "chrome-extension://abcdefg",
                        },
                        method="POST",
                    )
                ) as response:
                    body = json.loads(response.read().decode("utf-8"))
                self.assertEqual(response.status, 200)
                self.assertTrue(body["enabled"])
                self.assertEqual(body["capture_enabled_at"], 1763769600)
                registry.set_capture_enabled.assert_called_once_with(True, 1763769600)
        finally:
            bridge.stop()

    def _post(
        self,
        port: int,
        payload: bytes,
        token: str | None = TEST_TOKEN,
        origin: str | None = None,
        path: str = "/capture",
    ) -> Any:
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["X-Aurelia-Token"] = token
        if origin is not None:
            headers["Origin"] = origin
        return request.urlopen(
            request.Request(
                f"http://127.0.0.1:{port}{path}",
                data=payload,
                headers=headers,
                method="POST",
            )
        )

    def test_capture_endpoint_forwards_http_urls(self):
        captured: list[str] = []
        received = threading.Event()

        def capture(url: str, fmt: str | None = None) -> None:
            captured.append(url)
            received.set()

        bridge = BrowserCaptureServer(capture, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            payload = json.dumps({"url": "https://example.com/file.zip"}).encode("utf-8")
            with self._post(port, payload) as response:
                self.assertEqual(response.status, 202)
            self.assertTrue(received.wait(timeout=2))
            self.assertEqual(captured, ["https://example.com/file.zip"])
        finally:
            bridge.stop()

    def test_formats_echo_request_id_and_disable_caching(self):
        bridge = BrowserCaptureServer(on_probe=lambda url: {"title": url}, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            payload = json.dumps(
                {"url": "https://www.youtube.com/watch?v=fresh", "requestId": 123}
            ).encode("utf-8")
            with self._post(port, payload, path="/formats") as response:
                body = json.loads(response.read().decode("utf-8"))
                self.assertEqual(response.headers.get("Cache-Control"), "no-store, max-age=0")
            self.assertEqual(
                body, {"title": "https://www.youtube.com/watch?v=fresh", "requestId": 123}
            )
        finally:
            bridge.stop()

    def test_capture_echoes_request_id(self):
        captured = []
        bridge = BrowserCaptureServer(
            lambda url, fmt=None: captured.append(url), port=0, token=TEST_TOKEN
        )
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            payload = json.dumps(
                {"url": "https://www.youtube.com/watch?v=fresh", "requestId": 456}
            ).encode("utf-8")
            with self._post(port, payload) as response:
                body = json.loads(response.read().decode("utf-8"))
            self.assertEqual(body, {"status": "queued", "requestId": 456})
            self.assertEqual(captured, ["https://www.youtube.com/watch?v=fresh"])
        finally:
            bridge.stop()

    def test_rejected_capture_returns_conflict_to_preserve_browser_download(self):
        bridge = BrowserCaptureServer(lambda *args, **kwargs: "rejected", port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            payload = json.dumps(
                {
                    "url": "https://example.com/file.zip",
                    "browser_download_id": "10",
                    "start_time": "2026-11-22T12:00:00Z",
                    "state": "in_progress",
                }
            ).encode("utf-8")
            with self.assertRaises(HTTPError) as ctx:
                self._post(port, payload)
            self.assertEqual(ctx.exception.code, 409)
        finally:
            bridge.stop()

    def test_health_endpoint_returns_ready(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            with request.urlopen(f"http://127.0.0.1:{port}/health") as response:
                self.assertEqual(response.status, 200)
                body = json.loads(response.read().decode("utf-8"))
                self.assertEqual(body, {"status": "ready"})
        finally:
            bridge.stop()

    def test_open_app_endpoint_calls_launcher_and_returns_opening(self):
        launches = []
        bridge = BrowserCaptureServer(
            port=0,
            token=TEST_TOKEN,
            on_open_app=lambda: launches.append(True) or True,
        )
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            with self._post(port, b"{}", path="/open_app") as response:
                self.assertEqual(response.status, 202)
                self.assertEqual(json.loads(response.read()), {"status": "opening"})
            self.assertEqual(launches, [True])
        finally:
            bridge.stop()

    def test_open_app_endpoint_reports_launcher_failure(self):
        bridge = BrowserCaptureServer(port=0, token=TEST_TOKEN, on_open_app=lambda: False)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            with self.assertRaises(HTTPError) as ctx:
                self._post(port, b"{}", path="/open_app")
            self.assertEqual(ctx.exception.code, 503)
        finally:
            bridge.stop()

    def test_extension_preflight_allows_capture_method_and_headers(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            origin = "chrome-extension://abcdefg"
            preflight = request.Request(
                f"http://127.0.0.1:{port}/capture",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type,x-aurelia-token",
                },
                method="OPTIONS",
            )
            with request.urlopen(preflight) as response:
                self.assertEqual(response.status, 204)
                self.assertEqual(response.headers.get("Access-Control-Allow-Origin"), origin)
                self.assertIn("POST", response.headers.get("Access-Control-Allow-Methods", ""))
                self.assertIn(
                    "X-Aurelia-Token", response.headers.get("Access-Control-Allow-Headers", "")
                )
        finally:
            bridge.stop()

    def test_capture_rejects_non_http_urls(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            payload = json.dumps({"url": "ftp://example.com/file.zip"}).encode("utf-8")
            with self.assertRaises(HTTPError) as ctx:
                self._post(port, payload)
            self.assertEqual(ctx.exception.code, 400)
        finally:
            bridge.stop()

    def test_batch_capture_deduplicates_and_reports_count(self):
        captured: list[str] = []
        bridge = BrowserCaptureServer(
            lambda url, fmt=None: captured.append(url), port=0, token=TEST_TOKEN
        )
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            payload = json.dumps(
                {
                    "urls": [
                        "https://example.com/a.zip",
                        "https://example.com/a.zip",
                        "http://example.com/b.zip",
                    ]
                }
            ).encode("utf-8")
            with self._post(port, payload, path="/capture/batch") as response:
                self.assertEqual(response.status, 202)
                self.assertEqual(json.loads(response.read()), {"status": "queued", "count": 2})
            self.assertEqual(
                captured,
                ["https://example.com/a.zip", "http://example.com/b.zip"],
            )
        finally:
            bridge.stop()

    def test_batch_capture_rejects_invalid_batch_without_partial_queueing(self):
        captured: list[str] = []
        bridge = BrowserCaptureServer(captured.append, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            payload = json.dumps(
                {"urls": ["https://example.com/good.zip", "ftp://example.com/bad.zip"]}
            ).encode("utf-8")
            with self.assertRaises(HTTPError) as ctx:
                self._post(port, payload, path="/capture/batch")
            self.assertEqual(ctx.exception.code, 400)
            self.assertEqual(captured, [])

            oversized = json.dumps(
                {"urls": [f"https://example.com/{index}" for index in range(251)]}
            ).encode("utf-8")
            with self.assertRaises(HTTPError) as ctx:
                self._post(port, oversized, path="/capture/batch")
            self.assertEqual(ctx.exception.code, 400)
        finally:
            bridge.stop()

    def test_batch_capture_requires_token(self):
        captured: list[str] = []
        bridge = BrowserCaptureServer(captured.append, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            payload = json.dumps({"urls": ["https://example.com/file.zip"]}).encode("utf-8")
            with self.assertRaises(HTTPError) as ctx:
                self._post(port, payload, token=None, path="/capture/batch")
            self.assertEqual(ctx.exception.code, 403)
            self.assertEqual(captured, [])
        finally:
            bridge.stop()

    def test_capture_rejects_malformed_json(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            with self.assertRaises(HTTPError) as ctx:
                self._post(port, b"not json")
            self.assertEqual(ctx.exception.code, 400)
        finally:
            bridge.stop()

    def test_unknown_path_returns_404(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            with self.assertRaises(HTTPError) as ctx:
                request.urlopen(f"http://127.0.0.1:{port}/unknown")
            self.assertEqual(ctx.exception.code, 404)
        finally:
            bridge.stop()

    def test_start_is_idempotent(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0, token=TEST_TOKEN)
        bridge.start()
        bridge.start()  # Should not create a second server.
        try:
            self.assertIsNotNone(bridge._server)
        finally:
            bridge.stop()

    def test_stop_is_idempotent(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0, token=TEST_TOKEN)
        bridge.start()
        bridge.stop()
        bridge.stop()  # Should not raise.


class BridgeSecurityTests(unittest.TestCase):
    """A web page must not be able to queue downloads through the bridge."""

    def _bridge(self, captured: list[str]) -> BrowserCaptureServer:
        bridge = BrowserCaptureServer(captured.append, port=0, token=TEST_TOKEN)
        bridge.start()
        return bridge

    def test_capture_requires_valid_token(self):
        captured: list[str] = []
        bridge = self._bridge(captured)
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            payload = json.dumps({"url": "https://evil.example/x.zip"}).encode("utf-8")
            for bad_token in (None, "", "wrong-token"):
                with self.subTest(token=bad_token), self.assertRaises(HTTPError) as ctx:
                    request.urlopen(
                        request.Request(
                            f"http://127.0.0.1:{port}/capture",
                            data=payload,
                            headers=(
                                {"Content-Type": "application/json"}
                                if bad_token is None
                                else {
                                    "Content-Type": "application/json",
                                    "X-Aurelia-Token": bad_token,
                                }
                            ),
                            method="POST",
                        )
                    )
                self.assertEqual(ctx.exception.code, 403)
            self.assertEqual(captured, [])
        finally:
            bridge.stop()

    def test_capture_rejects_web_page_origin(self):
        captured: list[str] = []
        bridge = self._bridge(captured)
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            payload = json.dumps({"url": "https://evil.example/x.zip"}).encode("utf-8")
            with self.assertRaises(HTTPError) as ctx:
                request.urlopen(
                    request.Request(
                        f"http://127.0.0.1:{port}/capture",
                        data=payload,
                        headers={
                            "Content-Type": "application/json",
                            "X-Aurelia-Token": TEST_TOKEN,
                            "Origin": "https://evil.example",
                        },
                        method="POST",
                    )
                )
            self.assertEqual(ctx.exception.code, 403)
            self.assertEqual(captured, [])
        finally:
            bridge.stop()

    def test_capture_allows_extension_origin(self):
        captured: list[str] = []
        received = threading.Event()

        def capture(url: str, fmt: str | None = None) -> None:
            captured.append(url)
            received.set()

        bridge = BrowserCaptureServer(capture, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            payload = json.dumps({"url": "https://example.com/ok.zip"}).encode("utf-8")
            with request.urlopen(
                request.Request(
                    f"http://127.0.0.1:{port}/capture",
                    data=payload,
                    headers={
                        "Content-Type": "application/json",
                        "X-Aurelia-Token": TEST_TOKEN,
                        "Origin": "chrome-extension://abcdefg",
                    },
                    method="POST",
                )
            ) as response:
                self.assertEqual(response.status, 202)
            self.assertTrue(received.wait(timeout=2))
            self.assertEqual(captured, ["https://example.com/ok.zip"])
        finally:
            bridge.stop()

    def test_token_endpoint_rejects_web_origins(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            with self.assertRaises(HTTPError) as ctx:
                request.urlopen(
                    request.Request(
                        f"http://127.0.0.1:{port}/token",
                        headers={"Origin": "https://evil.example"},
                    )
                )
            self.assertEqual(ctx.exception.code, 403)
        finally:
            bridge.stop()

    def test_token_endpoint_allows_requests_without_origin(self):
        """Browsers may omit Origin on a simple cross-origin GET.

        Rejecting that case broke the extension while trying to defend against
        web pages, which always do send an Origin.
        """
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            with request.urlopen(f"http://127.0.0.1:{port}/token", timeout=10) as response:
                self.assertEqual(response.status, 200)
                body = json.loads(response.read().decode("utf-8"))
                self.assertEqual(body, {"token": TEST_TOKEN})
        finally:
            bridge.stop()

    def test_cross_site_fetch_without_origin_is_rejected(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            with self.assertRaises(HTTPError) as ctx:
                request.urlopen(
                    request.Request(
                        f"http://127.0.0.1:{port}/token",
                        headers={"Sec-Fetch-Site": "cross-site"},
                    )
                )
            self.assertEqual(ctx.exception.code, 403)
        finally:
            bridge.stop()

    def test_cors_origin_is_reflected_for_extensions(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            with request.urlopen(
                request.Request(
                    f"http://127.0.0.1:{port}/token",
                    headers={"Origin": "chrome-extension://abcdefg"},
                )
            ) as response:
                self.assertEqual(
                    response.headers.get("Access-Control-Allow-Origin"),
                    "chrome-extension://abcdefg",
                )
        finally:
            bridge.stop()

    def test_no_wildcard_cors_header_is_ever_sent(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            with self.assertRaises(HTTPError) as exc:
                request.urlopen(
                    request.Request(
                        f"http://127.0.0.1:{port}/token",
                        headers={"Origin": "https://evil.example"},
                    )
                )
            self.assertEqual(exc.exception.code, 403)
            self.assertIsNone(exc.exception.headers.get("Access-Control-Allow-Origin"))
        finally:
            bridge.stop()

    def test_token_endpoint_returns_secret_to_extensions(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            with request.urlopen(
                request.Request(
                    f"http://127.0.0.1:{port}/token",
                    headers={"Origin": "chrome-extension://abcdefg"},
                )
            ) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(json.loads(response.read().decode("utf-8")), {"token": TEST_TOKEN})
        finally:
            bridge.stop()

    def test_capture_rejects_oversized_payload(self):
        captured: list[str] = []
        bridge = self._bridge(captured)
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            payload = b"x" * (70 * 1024)
            with self.assertRaises(HTTPError) as ctx:
                request.urlopen(
                    request.Request(
                        f"http://127.0.0.1:{port}/capture",
                        data=payload,
                        headers={"Content-Type": "application/json", "X-Aurelia-Token": TEST_TOKEN},
                        method="POST",
                    )
                )
            self.assertEqual(ctx.exception.code, 400)
            self.assertEqual(captured, [])
        finally:
            bridge.stop()

    def test_token_is_generated_when_not_supplied(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0)
        self.assertTrue(bridge.token)
        self.assertGreaterEqual(len(bridge.token), 16)


if __name__ == "__main__":
    unittest.main()
