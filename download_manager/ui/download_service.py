from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

from download_manager.config_models import DownloadConfig
from download_manager.models import DownloadQueue, DownloadStatus
from download_manager.services import (
    ConversionService,
    FormatProber,
    HttpDownloader,
    ManifestDownloader,
    MediaExtractor,
    SchedulerService,
    WatermarkService,
)

logger = logging.getLogger(__name__)


class DownloadWorker(QRunnable):
    """QRunnable wrapper for download operations."""

    def __init__(
        self,
        service: Any,
        item: DownloadStatus,
        output_dir: str,
        on_progress: Callable,
        on_finished: Callable,
        on_error: Callable,
    ):
        super().__init__()
        self.setAutoDelete(True)
        self._service = service
        self._item = item
        self._output_dir = output_dir
        self._on_progress = on_progress
        self._on_finished = on_finished
        self._on_error = on_error

    def run(self) -> None:
        # This would be the actual download logic
        # For now, delegate to the download service
        pass


class DownloadService(QObject):
    """Bridge between UI ViewModels and download services."""

    download_started = Signal(object)  # DownloadStatus
    download_progress = Signal(object, int, int)  # DownloadStatus, downloaded, total
    download_finished = Signal(object, str)  # DownloadStatus, result_path
    download_failed = Signal(object, str)  # DownloadStatus, error
    download_paused = Signal(object)  # DownloadStatus

    def __init__(
        self,
        config: DownloadConfig,
        queue: DownloadQueue,
        http_downloader: HttpDownloader,
        media_extractor: MediaExtractor,
        manifest_downloader: ManifestDownloader,
        format_prober: FormatProber,
        conversion_service: ConversionService,
        watermark_service: WatermarkService,
        scheduler_service: SchedulerService,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._config = config
        self._queue = queue
        self._http = http_downloader
        self._media = media_extractor
        self._manifest = manifest_downloader
        self._prober = format_prober
        self._converter = conversion_service
        self._watermark = watermark_service
        self._scheduler = scheduler_service

        self._thread_pool = QThreadPool.globalInstance()
        self._active_workers: dict[str, Any] = {}

    @Slot()
    def start_queue(self, include_scheduled: bool = False) -> None:
        """Start all queued downloads."""
        ready_items = self._queue.ready_items(include_scheduled=include_scheduled)
        for item in ready_items:
            self._start_item(item)

    @Slot()
    def pause_queue(self) -> None:
        """Pause all active downloads."""
        self._queue.pause_all()
        for worker in self._active_workers.values():
            if hasattr(worker, "cancel"):
                worker.cancel()

    @Slot()
    def resume_queue(self) -> None:
        """Resume all paused downloads."""
        self._queue.resume_all()
        self.start_queue()

    @Slot()
    def resume_unfinished_downloads(self) -> None:
        """Resume incomplete downloads from previous sessions."""
        resumed = self._queue.resume_incomplete_items()
        for item in resumed:
            self._start_item(item)

    @Slot()
    def requeue_failed(self) -> None:
        """Requeue failed items for retry."""
        requeued = self._queue.requeue_failed_items()
        for item in requeued:
            self._start_item(item)

    def _start_item(self, item: DownloadStatus) -> None:
        """Start a single download item."""
        from download_manager.core.cancel_token import CancelToken

        CancelToken()
        item.ensure_cancel_event().clear()
        item.is_running = True
        item.is_paused = False
        item.error = ""
        self._queue.save_to_file(self._queue.storage_path)

        self.download_started.emit(item)

        # Create worker - this is simplified, real implementation would use
        # the actual service classes with async/await
        worker = DownloadWorker(
            service=self,
            item=item,
            output_dir=str(self._config.output_directory),
            on_progress=self._on_progress,
            on_finished=self._on_finished,
            on_error=self._on_error,
        )

        self._active_workers[str(id(item))] = worker
        self._thread_pool.start(worker)

    def _on_progress(self, item: DownloadStatus, downloaded: int, total: int) -> None:
        item.downloaded = downloaded
        item.total_size = total
        if total > 0:
            item.percent_complete = min(100.0, (downloaded / total) * 100.0)
        self.download_progress.emit(item, downloaded, total)
        self._queue.save_to_file(self._queue.storage_path)

    def _on_finished(self, item: DownloadStatus, result_path: str) -> None:
        item.is_running = False
        item.is_complete = True
        item.downloaded = item.total_size
        item.percent_complete = 100.0
        item.destination = result_path

        # Apply watermark removal if enabled
        if self._watermark.enabled and self._watermark.should_process(Path(result_path)):
            watermarked_path = self._watermark.remove_watermark(Path(result_path))
            result_path = str(watermarked_path)
        item.destination = str(result_path)

        self._queue.save_to_file(self._queue.storage_path)
        self._active_workers.pop(str(id(item)), None)
        self.download_finished.emit(item, result_path)

    def _on_error(self, item: DownloadStatus, error: str) -> None:
        item.is_running = False
        item.is_paused = True
        item.error = error
        self._queue.save_to_file(self._queue.storage_path)
        self._active_workers.pop(str(id(item)), None)
        self.download_failed.emit(item, error)

    @Slot(object)
    def pause_item(self, item: DownloadStatus) -> None:
        self._queue.pause_item(item)
        self.download_paused.emit(item)

    @Slot(object)
    def resume_item(self, item: DownloadStatus) -> None:
        self._queue.resume_item(item)
        if not item.is_complete:
            self._start_item(item)

    @Slot(object)
    def retry_item(self, item: DownloadStatus) -> bool:
        if self._queue.retry_item(item):
            self._start_item(item)
            return True
        return False

    @Slot(object)
    def remove_item(self, item: DownloadStatus) -> None:
        self._queue.remove_status(item)

    def probe_formats(self, url: str) -> Any:
        """Probe available formats for a URL."""
        import asyncio

        return asyncio.run(self._prober.probe(url))
