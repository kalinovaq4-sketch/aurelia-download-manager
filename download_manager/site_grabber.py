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

"""Site grabber: fetch a web page and extract downloadable links.

Mimics IDM's site grabber by scanning a page for links whose targets look
like downloadable files, then returning them for batch enqueueing.
"""

from __future__ import annotations

import html.parser
import urllib.parse
import urllib.request
from collections.abc import Iterable

from .url_validation import validate_url

DEFAULT_EXTENSIONS = {
    ".zip",
    ".rar",
    ".7z",
    ".tar",
    ".gz",
    ".bz2",
    ".xz",
    ".exe",
    ".msi",
    ".dmg",
    ".pkg",
    ".deb",
    ".rpm",
    ".mp4",
    ".mkv",
    ".avi",
    ".mov",
    ".mp3",
    ".wav",
    ".flac",
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".ppt",
    ".pptx",
    ".iso",
    ".img",
}


class _LinkExtractor(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        for name, value in attrs:
            if name.lower() == "href" and value:
                self.links.append(value)


def fetch_links(url: str, *, extensions: Iterable[str] | None = None) -> list[str]:
    """Return absolute URLs of downloadable files found on *url*.

    The URL is validated before any request is made so that grabbing a page on
    a private or loopback host cannot be used as an SSR foothold.
    """
    validated = validate_url(url)
    exts = {e.lower() for e in (extensions or DEFAULT_EXTENSIONS)}
    with urllib.request.urlopen(validated, timeout=30) as resp:
        data = resp.read().decode("utf-8", errors="replace")
    base = resp.geturl()
    parser = _LinkExtractor()
    parser.feed(data)
    result: list[str] = []
    seen: set[str] = set()
    for href in parser.links:
        absolute = urllib.parse.urljoin(base, href.strip())
        parsed = urllib.parse.urlparse(absolute)
        path = parsed.path.lower()
        if not any(path.endswith(ext) for ext in exts):
            continue
        if absolute in seen:
            continue
        seen.add(absolute)
        result.append(absolute)
    return result
