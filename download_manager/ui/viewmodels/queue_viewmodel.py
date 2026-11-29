from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    Property,
    QObject,
    QTimer,
    Signal,
    Slot,
)

from download_manager.filename import filename_from_url
from download_manager.models import DownloadQueue, DownloadStatus
from download_manager.ui.viewmodels.base import BaseViewModel, DownloadItemViewModel

# Filter constants
FILTER_ALL = "all"
FILTER_ACTIVE = "active"
FILTER_QUEUED = "queued"
FILTER_COMPLETE = "complete"
FILTER_FAILED = "failed"

SORT_PRIORITY = "priority"
SORT_NAME = "name"
SORT_SIZE = "size"
SORT_PROGRESS = "progress"
SORT_DATE = "date"


def matches_filter(item: DownloadStatus, filter_key: str) -> bool:
    if filter_key == FILTER_ACTIVE:
        return item.is_running
    if filter_key == FILTER_COMPLETE:
        return item.is_complete
    if filter_key == FILTER_FAILED:
        return bool(item.error)
    if filter_key == FILTER_QUEUED:
        return not (item.is_running or item.is_complete or bool(item.error))
    return True


def sort_items(
    items: list[DownloadStatus], sort_key: str, descending: bool = False
) -> list[DownloadStatus]:
    if sort_key == SORT_PRIORITY:
        return sorted(items, key=lambda item: (-int(item.priority), float(item.created_at)))

    ordered = sorted(items, key=lambda item: float(item.created_at))
    if sort_key == SORT_NAME:
        ordered.sort(key=lambda item: filename_from_url(item.url).lower(), reverse=descending)
    elif sort_key == SORT_SIZE:
        ordered.sort(key=lambda item: int(item.total_size), reverse=descending)
    elif sort_key == SORT_PROGRESS:
        ordered.sort(key=lambda item: float(item.percent_complete), reverse=descending)
    elif sort_key == SORT_DATE:
        ordered.sort(key=lambda item: float(item.created_at), reverse=descending)
    return ordered


class QueueViewModel(BaseViewModel):
    """View model for the download queue with filtering, sorting, and actions."""

    items_changed = Signal()
    filter_changed = Signal()
    selection_changed = Signal(object)
    stats_changed = Signal()

    def __init__(self, queue: DownloadQueue, download_service: Any, parent: QObject | None = None):
        super().__init__(parent)
        self._queue = queue
        self._download_service = download_service
        self._filter = FILTER_ALL
        self._category_filter = ""
        self._sort_key = SORT_PRIORITY
        self._sort_descending = False
        self._search_text = ""
        self._selected_index: int | None = None
        self._selected_item: DownloadItemViewModel | None = None

        # Connect to queue changes
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh)
        self._refresh_timer.start(500)

    @Property(str, notify=filter_changed)
    def filter(self) -> str:
        return self._filter

    @Slot(str)
    def set_filter(self, filter_key: str) -> None:
        if filter_key != self._filter:
            self._filter = filter_key
            self.filter_changed.emit()
            self.items_changed.emit()

    @Property(str, notify=filter_changed)
    def category_filter(self) -> str:
        return self._category_filter

    @Slot(str)
    def set_category_filter(self, category: str) -> None:
        if category != self._category_filter:
            self._category_filter = category
            self.filter_changed.emit()
            self.items_changed.emit()

    @Property(str, notify=filter_changed)
    def sort_key(self) -> str:
        return self._sort_key

    @Property(bool, notify=filter_changed)
    def sort_descending(self) -> bool:
        return self._sort_descending

    @Slot(str)
    def set_sort(self, sort_key: str, descending: bool = False) -> None:
        if sort_key != self._sort_key or descending != self._sort_descending:
            self._sort_key = sort_key
            self._sort_descending = descending
            self.filter_changed.emit()
            self.items_changed.emit()

    @Property(str, notify=filter_changed)
    def search_text(self) -> str:
        return self._search_text

    @Slot(str)
    def set_search(self, text: str) -> None:
        if text != self._search_text:
            self._search_text = text
            self.items_changed.emit()

    def visible_items(self) -> list[DownloadItemViewModel]:
        items = self._queue.ordered_items()

        # Apply filters
        filtered = []
        for item in items:
            if not matches_filter(item, self._filter):
                continue
            if self._category_filter and item.category != self._category_filter:
                continue
            if self._search_text:
                search_lower = self._search_text.lower()
                if (
                    search_lower not in item.url.lower()
                    and search_lower not in filename_from_url(item.url).lower()
                ):
                    continue
            filtered.append(item)

        # Apply sorting
        filtered = sort_items(filtered, self._sort_key, self._sort_descending)

        return [self._to_viewmodel(item) for item in filtered]

    @Property(int, notify=stats_changed)
    def total_count(self) -> int:
        return len(self._queue.items)

    @Property(int, notify=stats_changed)
    def active_count(self) -> int:
        return sum(1 for item in self._queue.items if item.is_running)

    @Property(int, notify=stats_changed)
    def queued_count(self) -> int:
        return sum(
            1
            for item in self._queue.items
            if not (item.is_running or item.is_complete or bool(item.error))
        )

    @Property(int, notify=stats_changed)
    def completed_count(self) -> int:
        return sum(1 for item in self._queue.items if item.is_complete)

    @Property(int, notify=stats_changed)
    def failed_count(self) -> int:
        return sum(1 for item in self._queue.items if bool(item.error))

    @Property(object, notify=selection_changed)
    def selected_item(self) -> DownloadItemViewModel | None:
        return self._selected_item

    @Slot(int)
    def select_item(self, index: int) -> None:
        items = self.visible_items()
        if 0 <= index < len(items):
            self._selected_index = index
            self._selected_item = items[index]
            self.selection_changed.emit(self._selected_item)

    def _to_viewmodel(self, item: DownloadStatus) -> DownloadItemViewModel:
        return DownloadItemViewModel(
            id=str(id(item)),  # Using object id as stable identifier
            url=item.url,
            destination=item.destination or "",
            filename=Path(item.destination).name
            if item.destination
            else filename_from_url(item.url),
            state=item.state_label,
            total_size=item.total_size,
            downloaded=item.downloaded,
            speed=item.speed,
            eta_seconds=item.eta_seconds,
            error=item.error,
            priority=item.priority,
            progress=item.percent_complete,
            category=item.category,
            convert_profile=item.convert_profile,
            media_format=item.media_format,
            metadata=item.metadata,
        )

    def _refresh(self) -> None:
        self.items_changed.emit()
        self.stats_changed.emit()

    # Queue actions
    @Slot()
    def start_all(self) -> None:
        self._download_service.start_queue(include_scheduled=True)

    @Slot()
    def pause_all(self) -> None:
        self._queue.pause_all()

    @Slot()
    def resume_all(self) -> None:
        self._queue.resume_all()

    @Slot()
    def resume_unfinished(self) -> None:
        self._download_service.resume_unfinished_downloads()

    @Slot()
    def retry_failed(self) -> None:
        self._queue.requeue_failed_items()

    @Slot()
    def remove_selected(self) -> None:
        if self._selected_item:
            status = next(
                (s for s in self._queue.items if s.url == self._selected_item.url),
                None,
            )
            if status is not None:
                self._queue.remove_status(status)
            self._selected_item = None
            self.selection_changed.emit(None)

    @Slot()
    def clear_queue(self) -> None:
        self._queue.clear()

    @Slot()
    def clear_completed(self) -> None:
        completed = [item for item in self._queue.items if item.is_complete]
        for item in completed:
            self._queue.remove_status(item)

    @Slot()
    def remove_failed(self) -> None:
        failed = [item for item in self._queue.items if item.error]
        for item in failed:
            self._queue.remove_status(item)
