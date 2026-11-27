from __future__ import annotations

import logging
from pathlib import Path

from ..protocols import WatermarkServiceProtocol

logger = logging.getLogger(__name__)


class WatermarkService(WatermarkServiceProtocol):
    def __init__(
        self, enabled: bool = False, position: str = "bottom-right", area_ratio: float = 0.20
    ):
        self._enabled = enabled
        self._position = position
        self._area_ratio = area_ratio

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._enabled = value

    def should_process(self, file_path: Path) -> bool:
        if not self._enabled:
            return False
        suffix = file_path.suffix.lower()
        return suffix in {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".wmv", ".m4v", ".ts"}

    def remove_watermark(self, file_path: Path) -> Path:
        # Placeholder - actual implementation would use FFmpeg with delogo filter
        logger.info("Watermark removal not implemented for %s", file_path)
        return file_path
