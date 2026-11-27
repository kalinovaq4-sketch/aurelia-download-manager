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

import argparse
import logging
import sys

from .__version__ import __version__
from .auto_start import (
    AutoStartManager,
    disable_auto_start,
    enable_auto_start,
)
from .config import DEFAULT_DOWNLOAD_DIRECTORY
from .download_manager import DownloadManager


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="download-manager",
        description="Aurelia Download Manager — high-performance HTTP(S) downloader.",
    )
    subparsers = parser.add_subparsers(dest="command")

    # --- default (download) ---
    dl_parser = subparsers.add_parser("download", help="Download one or more HTTP(S) URLs.")
    dl_parser.add_argument("urls", nargs="*", help="One or more HTTP/HTTPS URLs to download.")
    dl_parser.add_argument(
        "--output-dir",
        "-o",
        default=str(DEFAULT_DOWNLOAD_DIRECTORY),
        help="Directory where downloaded files are saved (default: %(default)s).",
    )
    dl_parser.add_argument(
        "--workers",
        "-w",
        type=int,
        default=None,
        help="Number of parallel segments per download (default: 32).",
    )

    # --- autostart ---
    auto_parser = subparsers.add_parser(
        "autostart", help="Manage OS auto-start (background service at boot)."
    )
    auto_parser.add_argument(
        "action",
        choices=["enable", "disable", "status"],
        help="Enable, disable, or check auto-start status.",
    )

    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable verbose (DEBUG-level) logging output.",
    )
    parser.add_argument(
        "--version",
        "-V",
        action="version",
        version=f"Aurelia Download Manager {__version__}",
    )
    return parser


def _cmd_download(args: argparse.Namespace) -> int:
    if not args.urls:
        logging.error("No URLs provided. Use 'download-manager download <url> ...'")
        return 1

    manager = DownloadManager(
        output_dir=args.output_dir,
        workers=args.workers,
    )

    try:
        targets = manager.download_many(args.urls, output_dir=args.output_dir)
    except (OSError, TimeoutError) as exc:
        logging.error("Batch download failed: %s", exc)
        return 1

    for target in targets:
        logging.info("Download complete: %s", target)

    return 0


def _cmd_autostart(args: argparse.Namespace) -> int:
    mgr = AutoStartManager()
    if args.action == "enable":
        ok = mgr.enable()
        logging.info("Auto-start: %s", "enabled" if ok else "failed")
        return 0 if ok else 1
    if args.action == "disable":
        ok = mgr.disable()
        logging.info("Auto-start: %s", "disabled" if ok else "failed")
        return 0 if ok else 1
    if args.action == "status":
        enabled = mgr.is_enabled()
        logging.info("Auto-start: %s", "enabled" if enabled else "disabled")
        return 0 if enabled else 1
    return 1


def main() -> int:
    parser = _build_parser()
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        datefmt="%H:%M:%S",
    )

    if not args.command or args.command == "download":
        if not args.command:
            if not args.urls:
                parser.print_help()
                return 0
        return _cmd_download(args)

    if args.command == "autostart":
        return _cmd_autostart(args)

    return 0


def autostart_main(argv: list[str] | None = None) -> int:
    """Entry point for the ``aurelia-autostart`` console script.

    Dispatches on the requested action.  This must not simply enable auto-start:
    a user running ``aurelia-autostart disable`` would otherwise be enabling it.
    """
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    arguments = list(sys.argv[1:] if argv is None else argv)
    action = arguments[0] if arguments else "status"
    manager = AutoStartManager()

    if action == "enable":
        ok = manager.enable()
        logging.info("Auto-start: %s", "enabled" if ok else "failed")
        return 0 if ok else 1
    if action == "disable":
        ok = manager.disable()
        logging.info("Auto-start: %s", "disabled" if ok else "failed")
        return 0 if ok else 1
    if action == "status":
        enabled = manager.is_enabled()
        logging.info("Auto-start: %s", "enabled" if enabled else "disabled")
        return 0 if enabled else 1

    logging.error("Unknown action %r. Use one of: enable, disable, status.", action)
    return 2


def enable_autostart() -> bool:
    """Backward-compatible shortcut."""
    return enable_auto_start()


def disable_autostart() -> bool:
    """Backward-compatible shortcut."""
    return disable_auto_start()


def is_autostart_enabled() -> bool:
    """Backward-compatible shortcut."""
    return AutoStartManager().is_enabled()


if __name__ == "__main__":
    sys.exit(main())
