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

"""Prepare the browser capture extension and explain how to load it.

No browser lets desktop software install an extension silently, so this module
does the parts it can do and then *tells the user the rest*. That instruction
used to be written with ``logger.info`` into a ``--windowed`` binary, where it
went nowhere; the guide dialog now shows it.
"""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import subprocess
import sys
import threading
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from urllib import request

from .auto_start import browser_service_command
from .resources import resource_path

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

logger = logging.getLogger(__name__)
_bridge_process_lock = threading.Lock()
_bridge_process: subprocess.Popen[bytes] | None = None

EXTENSION_SOURCE = resource_path("browser_extension")
INSTALL_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Aurelia" / "browser_extension"

BRIDGE_URL = "http://127.0.0.1:8765"
HEALTH_URL = f"{BRIDGE_URL}/health"


BROWSERS = {
    "Chrome": [
        Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
        / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)"))
        / "Google/Chrome/Application/chrome.exe",
    ],
    "Edge": [
        Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)"))
        / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
        / "Microsoft/Edge/Application/msedge.exe",
    ],
    "Firefox": [
        Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Mozilla Firefox/firefox.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)"))
        / "Mozilla Firefox/firefox.exe",
    ],
}

# Chrome and Edge load an unpacked extension from a folder and keep it across
# restarts. Firefox deliberately has no equivalent: about:debugging only accepts
# a *temporary* add-on that is dropped when the browser closes, and it wants the
# manifest.json file rather than the folder. Presenting Firefox alongside the
# others implied a permanent install that cannot be delivered.
PERSISTENT_BROWSERS = ("Chrome", "Edge")
TEMPORARY_ONLY_BROWSERS = ("Firefox",)

BROWSER_PAGES = {
    "Chrome": "chrome://extensions",
    "Edge": "edge://extensions",
    "Firefox": "about:debugging#/runtime/this-firefox",
}

# QPA platforms with no usable display, used by the offscreen test suite.
_HEADLESS_PLATFORMS = frozenset({"offscreen", "minimal"})


@dataclass(frozen=True)
class BrowserGuide:
    """How to load the extension into one detected browser."""

    name: str
    page: str
    persistent: bool
    #: Which file the browser's file picker has to be pointed at.
    picks: str
    steps: tuple[str, ...]


def detect_browsers() -> dict[str, Path]:
    found: dict[str, Path] = {}
    for name, candidates in BROWSERS.items():
        for candidate in candidates:
            if candidate.exists():
                found[name] = candidate
                break
    return found


def browser_guides(browsers: dict[str, Path] | None = None) -> list[BrowserGuide]:
    """Build per-browser instructions for the detected browsers.

    Kept free of Qt and of ``tr()`` so it stays unit-testable; the dialog calls
    ``tr()`` on the returned keys.
    """
    if browsers is None:
        browsers = detect_browsers()

    guides: list[BrowserGuide] = []
    for name in browsers:
        persistent = name in PERSISTENT_BROWSERS
        guides.append(
            BrowserGuide(
                name=name,
                page=BROWSER_PAGES[name],
                persistent=persistent,
                picks="folder" if persistent else "manifest.json",
                steps=(
                    ("browser.guide.step.open_page", "browser.guide.step.developer_mode")
                    if persistent
                    else ("browser.guide.step.open_page", "browser.guide.step.firefox_temporary")
                )
                + (
                    ("browser.guide.step.load_unpacked",)
                    if persistent
                    else ("browser.guide.step.firefox_manifest",)
                ),
            )
        )
    return guides


def install_extension_files() -> Path:
    if not EXTENSION_SOURCE.exists():
        raise FileNotFoundError(f"Browser extension source was not found: {EXTENSION_SOURCE}")
    INSTALL_DIR.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(EXTENSION_SOURCE, INSTALL_DIR, dirs_exist_ok=True)
    return INSTALL_DIR


def bridge_is_running(timeout: float = 1.0) -> bool:
    """Report whether the local capture bridge answers."""
    try:
        with request.urlopen(HEALTH_URL, timeout=timeout) as response:
            return bool(response.status == 200)
    except Exception:
        return False


def start_background_bridge() -> None:
    global _bridge_process

    if bridge_is_running():
        return

    with _bridge_process_lock:
        if _bridge_process is not None and _bridge_process.poll() is None:
            return

        flags = 0
        if os.name == "nt":
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        _bridge_process = subprocess.Popen(
            browser_service_command(),
            creationflags=flags,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )


def launch_extension_page(executable: Path, page: str) -> bool:
    """Open *page* in *executable*, falling back to the default browser."""
    try:
        subprocess.Popen(
            [str(executable), page],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return True
    except OSError:
        logger.warning("could not launch %s for %s", executable, page)
        try:
            webbrowser.open(page)
            return True
        except Exception:
            return False


def open_extension_pages(
    guides: list[BrowserGuide] | None = None, browsers: dict[str, Path] | None = None
) -> list[str]:
    """Open the extension page of every browser that can load it persistently.

    Returns the names that were opened. Browsers that only accept a temporary
    add-on are skipped: opening a page the user cannot complete leaves them worse
    off than not opening it, and the dialog explains that path instead.
    """
    if guides is None:
        guides = browser_guides(browsers)

    opened: list[str] = []
    for guide in guides:
        if not guide.persistent:
            logger.info(
                "%s only accepts temporary add-ons; left for the user to load manually",
                guide.name,
            )
            continue
        if launch_extension_page(BROWSERS[guide.name][0], guide.page):
            opened.append(guide.name)
    return opened


def _gui_available() -> bool:
    return os.environ.get("QT_QPA_PLATFORM", "").lower() not in _HEADLESS_PLATFORMS


def show_setup_guide(
    extension_dir: Path,
    guides: list[BrowserGuide],
    bridge_running: bool,
    *,
    parent: QWidget | None = None,
) -> bool:
    """Show the setup dialog. Returns True when the user accepted it.

    The return value is deliberately a plain bool: the caller only cares
    whether to go ahead and open the extension pages, and ``QDialog.exec()``
    happens to encode that as the int ``1``, which reads as a magic number at
    the call site.
    """
    from PySide6.QtWidgets import QDialog

    from .ui.browser_guide import BrowserGuideDialog

    dialog = BrowserGuideDialog(extension_dir, guides, bridge_running, parent)
    return dialog.exec() == QDialog.DialogCode.Accepted


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="AureliaBrowserSetup",
        description="Copy the Aurelia browser extension and show how to load it.",
    )
    parser.add_argument(
        "--no-gui",
        action="store_true",
        help="Do not show the setup dialog; only report through the log.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(list(argv if argv is not None else sys.argv[1:]))

    try:
        extension_dir = install_extension_files()
    except OSError as exc:
        logger.error("Browser extension could not be copied: %s", exc)
        if not _gui_available():
            return 1
        from .ui.browser_guide import show_browser_setup_error

        return show_browser_setup_error(str(exc))

    logger.info("Browser integration copied to: %s", extension_dir)

    start_background_bridge()
    guides = browser_guides()

    if args.no_gui or not _gui_available():
        open_extension_pages(guides)
        for guide in guides:
            logger.info(
                "%s (%s): %s",
                guide.name,
                "persistent" if guide.persistent else "temporary",
                guide.page,
            )
        return 0

    accepted = show_setup_guide(extension_dir, guides, bridge_is_running())
    # Leaving the dialog open and asking for a click on "Open extension pages"
    # beats spraying tabs at the user before they have read the instructions.
    if accepted:
        open_extension_pages(guides)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
