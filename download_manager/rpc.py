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

import json
import logging
import secrets
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .models import DownloadQueue

logger = logging.getLogger(__name__)

RPC_ORIGIN_PREFIXES = ("chrome-extension://", "moz-extension://", "safari-web-extension://")


class RPCServer:
    """JSON-RPC 2.0 compatible server for remote control of the download manager.

    Provides a secure HTTP endpoint for controlling downloads programmatically.
    Uses token-based authentication and CORS restrictions similar to the
    browser bridge for protection against CSRF attacks from web pages.
    """

    def __init__(
        self,
        queue: DownloadQueue,
        manager: Any,
        host: str = "127.0.0.1",
        port: int = 8766,
        token: str | None = None,
        allowed_origins: tuple[str, ...] = (),
    ):
        self.queue = queue
        self.manager = manager
        self.host = host
        self.port = port
        self.token = token if token is not None else secrets.token_urlsafe(32)
        self.allowed_origins = allowed_origins
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._methods: dict[str, Callable[..., Any]] = {}
        self._register_methods()

    def _register_methods(self) -> None:
        self.register_method("list_downloads", self._rpc_list_downloads)
        self.register_method("add_url", self._rpc_add_url)
        self.register_method("pause", self._rpc_pause)
        self.register_method("resume", self._rpc_resume)
        self.register_method("remove", self._rpc_remove)
        self.register_method("pause_all", self._rpc_pause_all)
        self.register_method("resume_all", self._rpc_resume_all)
        self.register_method("get_status", self._rpc_get_status)
        self.register_method("set_speed_limit", self._rpc_set_speed_limit)
        self.register_method("get_queue_stats", self._rpc_get_queue_stats)

    def register_method(self, name: str, func: Callable[..., Any]) -> None:
        self._methods[name] = func

    def _rpc_list_downloads(self, **kwargs: Any) -> list[dict[str, Any]]:
        return [item.to_dict() for item in self.queue.items]

    def _rpc_add_url(self, url: str, **kwargs: Any) -> dict[str, Any]:
        try:
            status = self.queue.add_url(url, **kwargs)
            return {"status": "queued", "id": id(status), "url": url}
        except Exception as exc:
            return {"status": "error", "error": str(exc)}

    def _rpc_pause(self, index: int | None = None, **kwargs: Any) -> dict[str, Any]:
        visible = self.queue.ordered_items()
        if index is not None and 0 <= index < len(visible):
            self.queue.pause_item(visible[index])
            return {"status": "paused"}
        return {"status": "error", "error": "invalid index"}

    def _rpc_resume(self, index: int | None = None, **kwargs: Any) -> dict[str, Any]:
        visible = self.queue.ordered_items()
        if index is not None and 0 <= index < len(visible):
            self.queue.resume_item(visible[index])
            return {"status": "resumed"}
        return {"status": "error", "error": "invalid index"}

    def _rpc_remove(self, index: int | None = None, **kwargs: Any) -> dict[str, Any]:
        visible = self.queue.ordered_items()
        if index is not None and 0 <= index < len(visible):
            self.queue.remove_status(visible[index])
            return {"status": "removed"}
        return {"status": "error", "error": "invalid index"}

    def _rpc_pause_all(self, **kwargs: Any) -> dict[str, Any]:
        self.queue.pause_all()
        return {"status": "all_paused"}

    def _rpc_resume_all(self, **kwargs: Any) -> dict[str, Any]:
        self.queue.resume_all()
        return {"status": "all_resumed"}

    def _rpc_get_status(self, index: int | None = None, **kwargs: Any) -> dict[str, Any]:
        visible = self.queue.ordered_items()
        if index is not None and 0 <= index < len(visible):
            return visible[index].to_dict()
        return {"status": "error", "error": "invalid index"}

    def _rpc_set_speed_limit(self, kilobytes: int, **kwargs: Any) -> dict[str, Any]:
        bytes_per_second = max(0, int(kilobytes)) * 1024
        self.manager.set_max_download_speed(bytes_per_second)
        return {"status": "ok", "speed_limit_bytes": bytes_per_second}

    def _rpc_get_queue_stats(self, **kwargs: Any) -> dict[str, Any]:
        active = sum(1 for item in self.queue.items if item.is_running)
        queued = sum(
            1
            for item in self.queue.items
            if not item.is_running
            and not item.is_complete
            and not item.is_paused
            and not item.error
        )
        complete = sum(1 for item in self.queue.items if item.is_complete)
        failed = sum(1 for item in self.queue.items if item.error)
        throughput = sum(item.speed for item in self.queue.items if item.is_running)
        return {
            "total": len(self.queue.items),
            "active": active,
            "queued": queued,
            "complete": complete,
            "failed": failed,
            "throughput": throughput,
        }

    def _is_extension_origin(self, origin: str | None) -> bool:
        return origin is not None and origin.startswith(RPC_ORIGIN_PREFIXES)

    def _is_authorized(self, token: str) -> bool:
        return secrets.compare_digest(token, self.token)

    def start(self) -> None:
        if self._server is not None:
            return
        methods = self._methods
        token = self.token
        allowed_origins = self.allowed_origins
        is_extension_origin = self._is_extension_origin
        is_authorized = self._is_authorized

        class Handler(BaseHTTPRequestHandler):
            def _cors_origin(self) -> str | None:
                origin = self.headers.get("Origin")
                if origin and (origin in allowed_origins or is_extension_origin(origin)):
                    return origin
                return None

            def _respond(self, status: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                origin = self._cors_origin()
                if origin:
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Vary", "Origin")
                    self.send_header(
                        "Access-Control-Allow-Headers", "Content-Type, X-Aurelia-Token"
                    )
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _check_auth(self) -> tuple[bool, str]:
                """Validate the request.

                Returns ``(allowed, error_message)``. A web-page origin is refused
                before the token is even inspected, so the failure reason names the
                real blocker rather than pretending the secret was wrong.
                """
                origin = self.headers.get("Origin")
                if origin and not is_extension_origin(origin):
                    return False, "origin not allowed"
                token_header = self.headers.get("X-Aurelia-Token", "")
                if not is_authorized(token_header):
                    return False, "invalid or missing token"
                return True, ""

            def do_OPTIONS(self) -> None:
                self._respond(204, {})

            def do_GET(self) -> None:
                if self.path == "/health":
                    self._respond(200, {"status": "ready"})
                    return
                if self.path == "/token":
                    allowed, error = self._check_auth()
                    if not allowed:
                        self._respond(403, {"error": error})
                        return
                    self._respond(200, {"token": token})
                    return
                self._respond(404, {"error": "not found"})

            def do_POST(self) -> None:
                if self.path != "/rpc":
                    self._respond(404, {"error": "not found"})
                    return
                allowed, error = self._check_auth()
                if not allowed:
                    self._respond(403, {"error": error})
                    return
                content_length = int(self.headers.get("Content-Length", 0))
                if content_length <= 0 or content_length > 1024 * 1024:
                    self._respond(400, {"error": "invalid payload length"})
                    return
                try:
                    payload = json.loads(self.rfile.read(content_length))
                    if not isinstance(payload, dict):
                        raise ValueError()
                except (json.JSONDecodeError, ValueError):
                    self._respond(
                        400, {"jsonrpc": "2.0", "error": {"code": -32700, "message": "Parse error"}}
                    )
                    return

                req_id = payload.get("id", None)
                if payload.get("jsonrpc") != "2.0":
                    self._respond(
                        400,
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {"code": -32600, "message": "Invalid Request"},
                        },
                    )
                    return

                method_name = payload.get("method", "")
                params = payload.get("params", {})
                if not isinstance(params, dict):
                    params = {}

                if method_name not in methods:
                    self._respond(
                        404,
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {
                                "code": -32601,
                                "message": f"Method not found: {method_name}",
                            },
                        },
                    )
                    return

                try:
                    result = methods[method_name](**params)
                    self._respond(200, {"jsonrpc": "2.0", "id": req_id, "result": result})
                except Exception as exc:
                    self._respond(
                        500,
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {"code": -32603, "message": str(exc)},
                        },
                    )

            def log_message(self, format: str, *args: Any) -> None:
                return

        self._server = ThreadingHTTPServer((self.host, self.port), Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="rpc-server", daemon=True
        )
        self._thread.start()
        logger.info("RPC server started on http://%s:%d", self.host, self.port)

    def stop(self) -> None:
        if self._server is None:
            return
        self._server.shutdown()
        self._server.server_close()
        self._server = None
        self._thread = None
        logger.info("RPC server stopped")


class RPCClient:
    """Client for communicating with the RPC server."""

    def __init__(self, host: str = "127.0.0.1", port: int = 8766, token: str | None = None):
        self.base_url = f"http://{host}:{port}"
        self.token = token
        self._client: Any = None

    def _ensure_client(self) -> Any:
        if self._client is None:
            try:
                import httpx
            except ImportError as exc:
                raise RuntimeError(
                    "httpx is required for RPC client. Install with: pip install httpx"
                ) from exc
            self._client = httpx.Client(timeout=30.0)
        return self._client

    def _request(
        self, method: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any] | list[dict[str, Any]]:
        client = self._ensure_client()
        headers = {}
        if self.token:
            headers["X-Aurelia-Token"] = self.token
        payload = {"jsonrpc": "2.0", "method": method, "params": params or {}, "id": 1}
        response = client.post(f"{self.base_url}/rpc", json=payload, headers=headers)
        response.raise_for_status()
        response_payload = response.json()
        if not isinstance(response_payload, dict):
            raise RuntimeError("RPC response must be a JSON object")
        if "error" in response_payload:
            error = response_payload["error"]
            message = (
                error.get("message", "RPC request failed") if isinstance(error, dict) else error
            )
            raise RuntimeError(str(message))

        result = response_payload.get("result")
        if isinstance(result, dict):
            return result
        if isinstance(result, list) and all(isinstance(item, dict) for item in result):
            return result
        raise RuntimeError("RPC response contains an invalid result")

    def _request_dict(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        result = self._request(method, params)
        if not isinstance(result, dict):
            raise RuntimeError("RPC method returned a non-object result")
        return result

    def list_downloads(self) -> list[dict[str, Any]]:
        result = self._request("list_downloads")
        if not isinstance(result, list):
            raise RuntimeError("RPC list_downloads returned a non-list result")
        return result

    def add_url(self, url: str, **kwargs: Any) -> dict[str, Any]:
        return self._request_dict("add_url", {"url": url, **kwargs})

    def pause(self, index: int) -> dict[str, Any]:
        return self._request_dict("pause", {"index": index})

    def resume(self, index: int) -> dict[str, Any]:
        return self._request_dict("resume", {"index": index})

    def remove(self, index: int) -> dict[str, Any]:
        return self._request_dict("remove", {"index": index})

    def pause_all(self) -> dict[str, Any]:
        return self._request_dict("pause_all")

    def resume_all(self) -> dict[str, Any]:
        return self._request_dict("resume_all")

    def get_status(self, index: int) -> dict[str, Any]:
        return self._request_dict("get_status", {"index": index})

    def set_speed_limit(self, kilobytes: int) -> dict[str, Any]:
        return self._request_dict("set_speed_limit", {"kilobytes": kilobytes})

    def get_queue_stats(self) -> dict[str, Any]:
        return self._request_dict("get_queue_stats")

    def close(self) -> None:
        if self._client is not None:
            self._client.close()


def run_server(
    host: str = "127.0.0.1",
    port: int = 8766,
    queue_path: str | None = None,
) -> None:
    """Run the RPC server."""

    from .download_manager import DownloadManager
    from .models import DownloadQueue

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        datefmt="%H:%M:%S",
    )

    queue = DownloadQueue.load_from_file(queue_path) if queue_path else DownloadQueue()
    manager = DownloadManager()
    server = RPCServer(queue, manager, host=host, port=port)
    server.start()
    logger.info("Aurelia RPC server listening on http://%s:%d", host, port)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        server.stop()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Aurelia Download Manager RPC Server")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host")
    parser.add_argument("--port", type=int, default=8766, help="Bind port")
    parser.add_argument("--queue", default=None, help="Queue file path")
    args = parser.parse_args()

    run_server(host=args.host, port=args.port, queue_path=args.queue)
