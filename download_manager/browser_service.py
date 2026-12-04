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

import logging
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from .auto_start import AutoStartManager
from .browser_bridge import BrowserCaptureServer
from .browser_setup import BRIDGE_URL, bridge_is_running
from .capture_inbox import publish_capture, window_is_alive
from .capture_registry import CaptureRegistry
from .config import DEFAULT_AUTO_START
from .download_manager import DownloadManager

logger = logging.getLogger(__name__)

#: How long to wait before retrying a port that is still held by the instance
#: that is shutting down. Long enough not to spin, short enough that a restart
#: of the app does not leave the extension talking to nothing.
BIND_RETRY_SECONDS = 2.0


def dispatch_capture(
    url: str,
    media_format: str | None,
    manager: DownloadManager,
    convert_profile: str = "",
    convert_quality: str = "",
    *,
    alive: Callable[[], bool] = window_is_alive,
    publish: Callable[..., object] = publish_capture,
    browser_download_id: str = "",
    start_time: str = "",
    state: str = "",
    request_headers: dict[str, str] | None = None,
) -> str:
    """Hand the capture to a running window, or park it for the next one.

    A window that is alive owns the download queue, so it is the only place that
    can list the download and show the progress panel. Handing it over rather
    than downloading in both processes is what stops the same file being fetched
    twice into two places that know nothing about each other.

    The service never starts a transfer on its own. A capture taken while the
    window is closed is published to the inbox and waits there; when the window
    opens it collects them and asks the user before downloading, which is what
    stops last week's links from resuming by themselves.

    Returns which route was taken: ``"window"`` or ``"service"``.
    """
    if browser_download_id or start_time or state:
        allowed = CaptureRegistry().is_event_allowed(
            browser_download_id=browser_download_id,
            start_time=start_time,
            state=state,
        )
        if not allowed:
            logger.info("Ignoring disabled or out-of-session capture")
            return "rejected"

    try:
        if browser_download_id or start_time or state:
            publish_kwargs: dict[str, object] = {
                "browser_download_id": browser_download_id,
                "start_time": start_time,
                "state": state,
            }
            if request_headers:
                publish_kwargs["request_headers"] = request_headers
            publish(url, media_format, convert_profile, convert_quality, **publish_kwargs)
        elif convert_profile:
            if request_headers:
                publish(
                    url,
                    media_format,
                    convert_profile,
                    convert_quality,
                    request_headers=request_headers,
                )
            else:
                publish(url, media_format, convert_profile, convert_quality)
        else:
            if request_headers:
                publish(url, media_format, request_headers=request_headers)
            else:
                publish(url, media_format)
    except OSError as exc:
        # Tell the browser to keep its copy when the inbox could not accept it.
        logger.warning("Could not publish the capture (%s); leaving it for later", exc)
        return "rejected"
    return "window" if alive() else "service"


def run() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        datefmt="%H:%M:%S",
    )
    if DEFAULT_AUTO_START:
        AutoStartManager().enable()
    manager = DownloadManager()

    def queue_capture(
        url: str,
        media_format: str | None = None,
        convert_profile: str = "",
        convert_quality: str = "",
        *,
        browser_download_id: str = "",
        start_time: str = "",
        state: str = "",
        request_headers: dict[str, str] | None = None,
    ) -> str:
        # The service never downloads on its own: it hands the capture to the
        # running window or parks it in the inbox for the next one to open.
        # The window then asks before transferring, which is what stops last
        # week's links from resuming by themselves.
        logger.info("Captured: %s (format=%s)", url, media_format or "auto")
        return dispatch_capture(
            url,
            media_format,
            manager,
            convert_profile,
            convert_quality,
            browser_download_id=browser_download_id,
            start_time=start_time,
            state=state,
            request_headers=request_headers,
        )

    def queue_dialog_request(
        url: str,
        media_format: str | None = None,
        convert_profile: str = "",
        convert_quality: str = "",
        *,
        browser_download_id: str = "",
        start_time: str = "",
        state: str = "",
        request_headers: dict[str, str] | None = None,
        title: str = "",
        ext: str = "",
        resolution: str = "",
        quality_label: str = "",
        estimated_size: int = 0,
        has_video: bool = False,
        request_id: int = 0,
    ) -> str:
        """Handle an immediate dialog request from the extension (IDM-style 2-step flow).

        This bypasses the capture inbox and writes to a separate directory watched
        by QFileSystemWatcher for near-zero latency dialog display.
        """
        logger.info(
            "Dialog request: %s (format=%s, quality=%s)", url, media_format or "auto", quality_label
        )
        try:
            from .capture_inbox import DialogRequest, publish_dialog_request

            dialog_request = DialogRequest(
                url=url,
                title=title,
                media_format=media_format or "",
                ext=ext,
                resolution=resolution,
                quality_label=quality_label,
                estimated_size=estimated_size,
                has_video=has_video,
                request_id=request_id,
            )
            publish_dialog_request(dialog_request)
        except OSError as exc:
            logger.warning("Could not publish dialog request (%s); leaving it for later", exc)
            return "rejected"
        return "window" if window_is_alive() else "service"

    def probe(url: str) -> dict[str, object]:
        return manager.probe_formats(url)

    def _capture_handler(
        url: str,
        media_format: str | None = None,
        convert_profile: str = "",
        convert_quality: str = "",
        *,
        browser_download_id: str = "",
        start_time: str = "",
        state: str = "",
        request_headers: dict[str, str] | None = None,
        # Dialog request parameters (IDM-style 2-step flow)
        title: str = "",
        ext: str = "",
        resolution: str = "",
        quality_label: str = "",
        estimated_size: int = 0,
        has_video: bool = False,
        request_id: int = 0,
    ) -> None:
        # Detect dialog request by presence of title/ext/resolution parameters
        if title or ext or resolution or quality_label or request_id:
            queue_dialog_request(
                url,
                media_format,
                convert_profile,
                convert_quality,
                browser_download_id=browser_download_id,
                start_time=start_time,
                state=state,
                request_headers=request_headers,
                title=title,
                ext=ext,
                resolution=resolution,
                quality_label=quality_label,
                estimated_size=estimated_size,
                has_video=has_video,
                request_id=request_id,
            )
        else:
            queue_capture(
                url,
                media_format,
                convert_profile,
                convert_quality,
                browser_download_id=browser_download_id,
                start_time=start_time,
                state=state,
                request_headers=request_headers,
            )

    server = BrowserCaptureServer(
        _capture_handler,
        on_probe=probe,
        on_open_app=open_desktop_app,
    )
    shutdown = threading.Event()
    _bind_when_possible(server, shutdown)

    if server.is_running:
        logger.info("Aurelia browser service listening on %s", BRIDGE_URL)
    try:
        shutdown.wait()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()


def open_desktop_app() -> bool:
    """Launch Aurelia or activate its existing single instance."""
    if getattr(sys, "frozen", False):
        executable = Path(sys.executable).resolve().with_name("AureliaDownloadManager.exe")
        if not executable.is_file():
            raise FileNotFoundError(f"Aurelia was not found at {executable}")
        command = [str(executable)]
        working_directory = str(executable.parent)
    else:
        command = [sys.executable, "-m", "download_manager"]
        working_directory = None

    subprocess.Popen(
        command,
        cwd=working_directory,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return True


def _bind_when_possible(server: BrowserCaptureServer, shutdown: threading.Event) -> None:
    """Serve until the port is free, rather than exiting when it is not.

    A service that exits on a taken port is indistinguishable from one that was
    never started: the extension simply reports that Aurelia is not running. The
    window where the old process still holds the socket is short, so retrying
    keeps capture working across an app restart instead of needing a respawn
    from the watchdog.
    """
    while not shutdown.is_set():
        try:
            server.start()
            return
        except OSError as exc:
            if bridge_is_running():
                logger.info("Another Aurelia bridge already answers on %s", BRIDGE_URL)
                return
            logger.warning(
                "Bridge port not available yet (%s); retrying in %.0fs",
                exc,
                BIND_RETRY_SECONDS,
            )
            shutdown.wait(BIND_RETRY_SECONDS)


if __name__ == "__main__":
    run()
