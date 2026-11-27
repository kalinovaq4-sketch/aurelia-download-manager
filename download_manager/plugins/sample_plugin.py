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

"""Sample plugin demonstrating the plugin interface."""

from __future__ import annotations

import logging
from pathlib import Path

from download_manager.plugin_manager import PluginInterface

logger = logging.getLogger(__name__)


class SamplePlugin(PluginInterface):
    """A sample plugin that demonstrates the plugin interface."""

    name = "sample"
    version = "1.0.0"
    description = "Sample plugin demonstrating the plugin interface"
    author = "Aurelia Team"

    def on_download_completed(self, url: str, destination: str, size: int) -> None:
        logger.info(
            "Sample plugin: Download completed: %s -> %s (%d bytes)", url, destination, size
        )

    def on_download_failed(self, url: str, error: str) -> None:
        logger.warning("Sample plugin: Download failed: %s (%s)", url, error)

    def process_url(self, url: str) -> str | None:
        """Example: Add query parameter for tracking."""
        if "?" not in url:
            return f"{url}?utm_source=aurelia"
        return f"{url}&utm_source=aurelia"

    def post_process(self, file_path: str) -> str | None:
        """Example: Log file information."""
        path = Path(file_path)
        if path.exists():
            logger.debug("Post-processing: %s (%d bytes)", file_path, path.stat().st_size)
        return None

    def get_metadata(self) -> dict:
        return {"sample_metadata": True}
