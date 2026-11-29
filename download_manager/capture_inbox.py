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

"""Hand a browser capture from the bridge process to the running window.

The bridge is a separate process so that capture keeps working with the window
closed. That split has a cost: a capture taken while the window *is* open lands
in the service's own download, invisible to the queue, so nothing appears in the
window and the progress panel has nothing to follow.

This module is the handover. The service publishes each capture as its own small
file and lets the window collect it; the window says it is alive with a heartbeat
file, and the service only falls back to downloading by itself when no heartbeat
is fresh. Two rules keep it safe:

* One file per capture, written atomically. Two processes never write the same
  file, so neither can truncate what the other is reading, and a crash halfway
  through publishing leaves a file that fails to parse and gets discarded rather
  than a capture stuck forever in a queue nobody can see.
* The window is the only writer of the download queue. A capture is collected by
  reading it and then deleting that one file, so a crash mid-collect replays the
  capture instead of dropping it.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

#: A heartbeat older than this means the window is gone or wedged, and the
#: service takes the capture itself. The window beats roughly four times a
#: second, so two seconds is several missed beats rather than one slow tick.
HEARTBEAT_MAX_AGE_SECONDS = 2.0

#: Bounds the inbox if the window never drains it: enough for a long unattended
#: session, small enough that listing the directory stays cheap.
MAX_INBOX_ENTRIES = 200

_CAPTURE_PREFIX = "capture-"
_CAPTURE_SUFFIX = ".json"
_HEARTBEAT_NAME = "window-alive.json"
_DIALOG_PREFIX = "dialog-"
_DIALOG_SUFFIX = ".json"


@dataclass(frozen=True)
class CaptureRequest:
    """One browser download event requested from Aurelia."""

    url: str
    media_format: str = ""
    convert_profile: str = ""
    convert_quality: str = ""
    browser_download_id: str = ""
    start_time: str = ""
    state: str = ""
    request_headers: dict[str, str] | None = None


@dataclass(frozen=True)
class DialogRequest:
    """Immediate dialog request from the browser extension (IDM-style flow)."""

    url: str
    title: str
    media_format: str
    ext: str
    resolution: str
    quality_label: str
    estimated_size: int
    has_video: bool
    request_id: int


def inbox_dir() -> Path:
    """Where the two processes agree to meet.

    ``%LOCALAPPDATA%`` rather than ``%APPDATA%``: these are handover files for a
    background service, not documents a user would expect to find or back up,
    and a roaming profile would carry them between machines.
    """
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Aurelia"
    return base / "capture-inbox"


def dialog_dir() -> Path:
    """Directory for immediate dialog requests (IDM-style 2-step flow)."""
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Aurelia"
    return base / "dialog-requests"


def publish_capture(
    url: str,
    media_format: str | None = None,
    convert_profile: str = "",
    convert_quality: str = "",
    *,
    browser_download_id: str = "",
    start_time: str = "",
    state: str = "",
    request_headers: dict[str, str] | None = None,
) -> Path:
    """Write *url* to the inbox for the window to collect.

    Returns the file written, so callers can log or test it. The name is prefixed
    with a fixed-width timestamp so a plain directory listing is already in
    capture order without reading anything.
    """
    directory = inbox_dir()
    directory.mkdir(parents=True, exist_ok=True)
    name = (
        f"{_CAPTURE_PREFIX}{time.time_ns():024d}-{os.getpid()}-{_next_sequence()}{_CAPTURE_SUFFIX}"
    )
    target = directory / name
    payload = {
        "url": url,
        "media_format": media_format or "",
        "convert_profile": convert_profile,
        "convert_quality": convert_quality,
        "browser_download_id": browser_download_id,
        "start_time": start_time,
        "state": state,
        **({"request_headers": dict(request_headers)} if request_headers else {}),
        "created": time.time(),
    }
    # Write beside the target and replace, so the window never lists a
    # half-written file.
    staging = directory / f".{name}.partial"
    staging.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(staging, target)
    _trim_inbox(directory)
    return target


def publish_dialog_request(request: DialogRequest) -> Path:
    """Write an immediate dialog request for the window to pick up instantly.

    Uses a separate directory watched by QFileSystemWatcher for near-zero latency.
    """
    directory = dialog_dir()
    directory.mkdir(parents=True, exist_ok=True)
    name = f"{_DIALOG_PREFIX}{time.time_ns():024d}-{os.getpid()}-{_next_sequence()}{_DIALOG_SUFFIX}"
    target = directory / name
    payload = {
        "url": request.url,
        "title": request.title,
        "media_format": request.media_format,
        "ext": request.ext,
        "resolution": request.resolution,
        "quality_label": request.quality_label,
        "estimated_size": request.estimated_size,
        "has_video": request.has_video,
        "request_id": request.request_id,
        "created": time.time(),
    }
    staging = directory / f".{name}.partial"
    staging.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(staging, target)
    return target


def drain_captures(limit: int = 25) -> list[CaptureRequest]:
    """Collect and delete up to *limit* published captures, oldest first.

    Anything unreadable is removed rather than raised on: a capture is a
    convenience, and one corrupt file must not stop the rest from arriving or
    keep reappearing on every tick.
    """
    directory = inbox_dir()
    if not directory.is_dir():
        return []

    collected: list[CaptureRequest] = []
    for path in _pending_files(directory, _CAPTURE_PREFIX, _CAPTURE_SUFFIX)[:limit]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            url = str(payload.get("url") or "")
            if not url:
                raise ValueError("capture has no url")
            request = CaptureRequest(
                url=url,
                media_format=str(payload.get("media_format") or ""),
                convert_profile=str(payload.get("convert_profile") or ""),
                convert_quality=str(payload.get("convert_quality") or ""),
                browser_download_id=str(payload.get("browser_download_id") or ""),
                start_time=str(payload.get("start_time") or ""),
                state=str(payload.get("state") or ""),
                request_headers=(
                    dict(payload.get("request_headers"))
                    if isinstance(payload.get("request_headers"), dict)
                    and payload.get("request_headers")
                    else None
                ),
            )
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("Discarding unreadable capture %s: %s", path.name, exc)
            _discard(path)
            continue
        # Delete only after the payload is in hand: a crash here replays the
        # capture, whereas deleting first would lose it.
        _discard(path)
        collected.append(request)
    return collected


def drain_dialog_requests() -> list[DialogRequest]:
    """Collect and delete all pending dialog requests, newest first (most recent click wins)."""
    directory = dialog_dir()
    if not directory.is_dir():
        return []

    collected: list[DialogRequest] = []
    # Process newest first - user's latest click should win
    files = _pending_files(directory, _DIALOG_PREFIX, _DIALOG_SUFFIX)
    files.reverse()  # newest first
    for path in files:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            url = str(payload.get("url") or "")
            if not url:
                raise ValueError("dialog request has no url")
            request = DialogRequest(
                url=url,
                title=str(payload.get("title") or ""),
                media_format=str(payload.get("media_format") or ""),
                ext=str(payload.get("ext") or ""),
                resolution=str(payload.get("resolution") or ""),
                quality_label=str(payload.get("quality_label") or ""),
                estimated_size=int(payload.get("estimated_size") or 0),
                has_video=bool(payload.get("has_video", False)),
                request_id=int(payload.get("request_id") or 0),
            )
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("Discarding unreadable dialog request %s: %s", path.name, exc)
            _discard(path)
            continue
        _discard(path)
        collected.append(request)
    return collected


def touch_heartbeat() -> None:
    """Record that the window is alive and draining the inbox."""
    directory = inbox_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / _HEARTBEAT_NAME
        staging = directory / f".{_HEARTBEAT_NAME}.partial"
        staging.write_text(json.dumps({"beat": time.time()}), encoding="utf-8")
        os.replace(staging, target)
    except OSError as exc:
        # A missing heartbeat only means the service downloads by itself, which
        # is the behaviour from before the handover existed.
        logger.debug("Could not write the window heartbeat: %s", exc)


def window_is_alive(max_age: float = HEARTBEAT_MAX_AGE_SECONDS) -> bool:
    """Whether a window has beaten recently enough to be collecting captures."""
    try:
        payload = json.loads((inbox_dir() / _HEARTBEAT_NAME).read_text(encoding="utf-8"))
        beat = float(payload["beat"])
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return False
    return (time.time() - beat) <= max_age


def _pending_files(directory: Path, prefix: str, suffix: str) -> list[Path]:
    """Published files, oldest first, ignoring staging files."""
    try:
        names = sorted(
            entry.name
            for entry in os.scandir(directory)
            if entry.is_file()
            and entry.name.startswith(prefix)
            and entry.name.endswith(suffix)
        )
    except OSError as exc:
        logger.warning("Could not read directory %s: %s", directory, exc)
        return []
    return [directory / name for name in names]


def _discard(path: Path) -> None:
    try:
        path.unlink()
    except OSError as exc:
        logger.warning("Could not clear file %s: %s", path.name, exc)


def _trim_inbox(directory: Path) -> None:
    """Keep the inbox bounded if nothing is ever collecting it.

    Only reached when the window is not running, which is exactly when the
    service is downloading the capture itself and the leftover file has already
    served its purpose.
    """
    pending = _pending_files(directory, _CAPTURE_PREFIX, _CAPTURE_SUFFIX)
    surplus = len(pending) - MAX_INBOX_ENTRIES
    for path in pending[:surplus] if surplus > 0 else []:
        _discard(path)


_counter = 0


def _next_sequence() -> int:
    """A per-process counter, so two captures in the same nanosecond differ."""
    global _counter
    _counter = (_counter + 1) % 1000
    return _counter
