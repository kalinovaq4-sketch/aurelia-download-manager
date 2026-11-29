from __future__ import annotations

import contextlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QObject, QTimer


@dataclass(frozen=True)
class DownloadItemViewModel:
    """Immutable view model for a single download item."""

    id: str
    url: str
    destination: str
    filename: str
    state: str
    total_size: int
    downloaded: int
    speed: float
    eta_seconds: float
    error: str
    priority: int
    progress: float
    category: str
    convert_profile: str
    media_format: str
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def formatted_speed(self) -> str:
        from download_manager.progress import format_speed_full

        return format_speed_full(self.speed)

    @property
    def formatted_eta(self) -> str:
        from download_manager.progress import format_eta

        return format_eta(self.eta_seconds)

    @property
    def formatted_downloaded(self) -> str:
        from download_manager.progress import format_bytes

        return format_bytes(self.downloaded)

    @property
    def formatted_total(self) -> str:
        from download_manager.progress import format_bytes

        return format_bytes(self.total_size)

    @property
    def display_name(self) -> str:
        return self.filename or self.url


class BaseViewModel(QObject):
    """Base class for all view models with common functionality."""

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._pending_updates: dict[str, Callable] = {}
        self._update_timer = QTimer(self)
        self._update_timer.setSingleShot(True)
        self._update_timer.timeout.connect(self._flush_updates)

    def _schedule_update(self, key: str, callback: Callable) -> None:
        self._pending_updates[key] = callback
        if not self._update_timer.isActive():
            self._update_timer.start(16)  # ~60fps

    def _flush_updates(self) -> None:
        for callback in self._pending_updates.values():
            with contextlib.suppress(Exception):
                callback()
        self._pending_updates.clear()
