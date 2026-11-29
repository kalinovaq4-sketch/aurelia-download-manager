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

"""Coordinators for browser capture bridge, clipboard monitoring, and dialog inbox."""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer
from PySide6.QtWidgets import QApplication

from download_manager.browser_setup import bridge_is_running, start_background_bridge
from download_manager.capture_inbox import DialogRequest, drain_dialog_requests
from download_manager.categories import category_directory, category_for_url
from download_manager.filename import filename_from_url, sanitize_filename
from download_manager.i18n import tr
from download_manager.url_validation import validate_url

if TYPE_CHECKING:
    from download_manager.models import DownloadStatus
    from download_manager.ui.main_window import DownloadWindow

logger = logging.getLogger(__name__)

BRIDGE_PROBE_TIMEOUT_SECONDS = 2.0
BRIDGE_RESTART_ATTEMPTS = 3


class BridgeCoordinator(QObject):
    """Manages browser bridge health checks, capture inbox, dialog requests, and clipboard."""

    def __init__(self, window: DownloadWindow) -> None:
        super().__init__(window)
        self._window = window
        self._bridge_misses = 0
        self._bridge_check_lock = threading.Lock()
        self._dialog_watcher: QFileSystemWatcher | None = None

    @staticmethod
    def dialog_dir() -> Path:
        base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Aurelia"
        return base / "dialog-requests"

    def install_dialog_watcher(self) -> QFileSystemWatcher:
        watcher = QFileSystemWatcher(self._window)
        watcher.directoryChanged.connect(self._window._on_dialog_request)
        target_dir = self.dialog_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        watcher.addPath(str(target_dir))
        self._dialog_watcher = watcher
        return watcher

    def check_bridge_alive(self) -> None:
        """Restart the capture bridge off the GUI thread if it stopped answering."""
        if not self._bridge_check_lock.acquire(blocking=False):
            return

        def check_bridge() -> None:
            try:
                self.ensure_bridge()
            except Exception as exc:
                logger.warning("Could not check or restart the browser bridge: %s", exc)
            finally:
                self._bridge_check_lock.release()

        try:
            threading.Thread(target=check_bridge, daemon=True).start()
        except Exception as exc:
            self._bridge_check_lock.release()
            logger.warning("Could not start browser bridge watchdog check: %s", exc)

    def ensure_bridge(self) -> None:
        if bridge_is_running(timeout=BRIDGE_PROBE_TIMEOUT_SECONDS):
            self._bridge_misses = 0
            return
        self._bridge_misses += 1
        if self._bridge_misses > BRIDGE_RESTART_ATTEMPTS:
            return
        logger.info("Capture bridge did not answer; starting it again")
        start_background_bridge()

    def on_dialog_request(self, path: str) -> None:
        """Handle immediate IDM-style dialog requests written by the browser extension."""
        watcher = getattr(self._window, "_dialog_watcher", self._dialog_watcher)
        if watcher is not None:
            watcher.addPath(path)

        requests = drain_dialog_requests()
        if not requests:
            return

        request = requests[0]
        logger.info("Dialog request received: %s (quality=%s)", request.url, request.quality_label)
        QTimer.singleShot(0, lambda: self._window._show_dialog_request_dialog(request))

    def show_dialog_request_dialog(self, request: object) -> None:
        if not isinstance(request, DialogRequest):
            return
        try:
            url = validate_url(request.url)
        except ValueError as exc:
            logger.warning("Invalid URL in dialog request: %s", exc)
            return

        title = request.title or "Video"
        safe_title = sanitize_filename(title)
        ext = request.ext or (".mp4" if request.has_video else ".mp3")
        filename = (
            safe_title if safe_title.lower().endswith(ext.lower()) else f"{safe_title}{ext}"
        )

        category = "Music" if not request.has_video else "Video"
        category_directory(Path(self._window.manager.output_dir), category)

        estimated_size = request.estimated_size or 0
        content_type = "video/mp4" if request.has_video else "audio/mpeg"

        if not request.has_video:
            category = "Music"
            filename = sanitize_filename(f"{Path(filename).stem}.mp3")

        metadata: dict[str, object] = {
            "filename": filename,
            "size": estimated_size,
            "content_type": content_type,
            "resume_supported": None,
            "source_domain": urlsplit(url).hostname or "",
            "probe_error": "",
            "size_is_approximate": True,
        }

        self._window._show_download_confirmation(
            url=url,
            scheduled_at=0.0,
            metadata=metadata,
            media_format=request.media_format,
            convert_profile="mp3" if not request.has_video else "",
            convert_quality="192k" if not request.has_video else "",
        )

    def collect_browser_captures(
        self,
        *,
        touch_heartbeat_fn: Callable[[], None],
        drain_captures_fn: Callable[[], list[object]],
    ) -> None:
        """Claim captures queued by the browser extension bridge."""
        window = self._window
        touch_heartbeat_fn()
        try:
            captures = drain_captures_fn()
        except OSError:
            return
        if not captures:
            return

        latest: DownloadStatus | None = None
        for capture in captures:
            raw_url = str(getattr(capture, "url", "") or "")
            try:
                capture_url = validate_url(raw_url)
            except ValueError as exc:
                window.status_label.setText(str(exc))
                continue

            browser_download_id = str(getattr(capture, "browser_download_id", "") or "")
            start_time = str(getattr(capture, "start_time", "") or "")
            state = str(getattr(capture, "state", "") or "")
            if browser_download_id or start_time or state:
                claimed, _fingerprint = window._capture_registry.claim_event(
                    capture_url,
                    browser_download_id=browser_download_id,
                    start_time=start_time,
                    state=state,
                )
                if not claimed:
                    continue

            convert_profile = str(getattr(capture, "convert_profile", "") or "")
            convert_quality = str(getattr(capture, "convert_quality", "") or "")
            media_format = str(getattr(capture, "media_format", "") or "")
            request_headers = getattr(capture, "request_headers", None)

            proceed, duplicate_destination, allow_duplicate = window._duplicate_preflight(
                capture_url,
                filename_from_url(capture_url),
                0,
                "Music" if convert_profile == "mp3" else category_for_url(capture_url),
            )
            if not proceed:
                continue
            if (
                window.queue.duplicate_detection
                and not allow_duplicate
                and window.queue.has_url(
                    capture_url,
                    media_format=media_format,
                    convert_profile=convert_profile,
                    convert_quality=convert_quality,
                )
            ):
                continue
            if (
                window.queue.duplicate_detection
                and not allow_duplicate
                and window.queue.has_existing_file(capture_url, window.manager.output_dir)
            ):
                continue
            try:
                status = window.queue.add_url(
                    capture_url,
                    destination=duplicate_destination,
                    media_format=media_format,
                    convert_profile=convert_profile,
                    convert_quality=convert_quality,
                    auto_start=window._auto_start_downloads(),
                    metadata={"request_headers": request_headers} if request_headers else {},
                    allow_duplicate=allow_duplicate,
                )
            except ValueError as exc:
                window.status_label.setText(str(exc))
                continue
            latest = status

        if latest is None:
            return
        window.status_label.setText(tr("status.url_queued"))
        window._render_queue()
        window._show_download_popup(latest)
        window._start_auto_items()

    def on_clipboard_changed(self) -> None:
        window = self._window
        if not window._clipboard_monitor_enabled:
            return
        clipboard = QApplication.clipboard()
        if clipboard is None:
            return
        text = clipboard.text()
        if not text or len(text) > 64 * 1024:
            return

        scheduled_at = window._scheduled_start_time()
        auto_start = window._auto_start_downloads()
        queued = 0
        seen: set[str] = set()
        for line in text.splitlines():
            candidate = line.strip()
            if not candidate or len(candidate) > 8192 or candidate in seen:
                continue
            try:
                validate_url(candidate)
            except ValueError:
                continue
            seen.add(candidate)
            if window.queue.duplicate_detection and window.queue.has_url(
                candidate,
                media_format="",
                convert_profile="",
                convert_quality="",
            ):
                continue
            if window.queue.duplicate_detection and window.queue.has_existing_file(
                candidate, window.manager.output_dir
            ):
                continue
            try:
                window.queue.add_url(
                    candidate, scheduled_at=scheduled_at, auto_start=auto_start
                )
            except ValueError:
                continue
            queued += 1
            if queued >= 50:
                break

        if queued:
            window.status_bar.showMessage(f"QUEUED {queued} CLIPBOARD URL(S)")
            window._render_queue()
            window._start_auto_items()
