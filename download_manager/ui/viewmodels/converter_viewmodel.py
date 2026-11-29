from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import shiboken6
except ImportError:  # pragma: no cover - shiboken6 is always present with PySide6
    shiboken6: Any = None  # type: ignore[no-redef]

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from download_manager.converter import conversion_profiles, suggest_profiles
from download_manager.services import ConversionService
from download_manager.ui.viewmodels.base import BaseViewModel


@dataclass
class ConversionTask:
    id: str
    source: str
    profile: str
    status: str  # pending, running, completed, failed
    progress: float
    error: str
    output_path: str


class ConverterViewModel(BaseViewModel):
    """View model for media conversion queue."""

    tasks_changed = Signal()
    profiles_changed = Signal()
    conversion_started = Signal(str)
    conversion_finished = Signal(str, bool)  # task_id, success

    def __init__(self, conversion_service: ConversionService, parent: QObject | None = None):
        super().__init__(parent)
        self._service = conversion_service
        self._tasks: list[ConversionTask] = []
        self._profiles = list(conversion_profiles())
        self._next_id = 0

    @Property(list, notify=profiles_changed)
    def available_profiles(self) -> list[str]:
        return [p.key for p in self._profiles]

    @Property(list, notify=tasks_changed)
    def tasks(self) -> list[ConversionTask]:
        return self._tasks

    @Slot(str)
    def suggest_profiles_for(self, source_path: str) -> list[str]:
        profiles = suggest_profiles(Path(source_path))
        return [p.key for p in profiles]

    @Slot(str, str, str)
    def add_conversion(self, source: str, profile: str, audio_bitrate: str = "") -> str:
        task_id = f"conv_{self._next_id}"
        self._next_id += 1

        task = ConversionTask(
            id=task_id,
            source=source,
            profile=profile,
            status="pending",
            progress=0.0,
            error="",
            output_path="",
        )
        self._tasks.append(task)
        self.tasks_changed.emit()

        # Start conversion asynchronously
        self._run_conversion(task, audio_bitrate)
        return task_id

    @Slot(str)
    def remove_task(self, task_id: str) -> None:
        self._tasks = [t for t in self._tasks if t.id != task_id]
        self.tasks_changed.emit()

    @Slot()
    def clear_completed(self) -> None:
        self._tasks = [t for t in self._tasks if t.status not in ("completed", "failed")]
        self.tasks_changed.emit()

    @Slot()
    def clear_all(self) -> None:
        self._tasks.clear()
        self.tasks_changed.emit()

    def _run_conversion(self, task: ConversionTask, audio_bitrate: str) -> None:
        # This would run in a thread pool in a real implementation
        # For now, we'll use a simple approach
        task.status = "running"
        self.tasks_changed.emit()
        self.conversion_started.emit(task.id)

        # Use QTimer to simulate async for now
        # In production, use QThreadPool or asyncio
        QTimer.singleShot(
            100,
            lambda: (
                self._execute_conversion(task, audio_bitrate)
                if (shiboken6.isValid(self) if shiboken6 else True)
                else None
            ),
        )

    def _execute_conversion(self, task: ConversionTask, audio_bitrate: str) -> None:
        import threading

        def run_in_thread() -> None:
            try:
                from download_manager.core.cancel_token import CancelToken

                cancel_token = CancelToken()

                def progress_callback(fraction: float) -> None:
                    task.progress = fraction
                    self.tasks_changed.emit()

                output = self._service.convert(
                    Path(task.source),
                    task.profile,
                    progress=progress_callback,
                    cancel=cancel_token,
                    audio_bitrate=audio_bitrate or None,
                )
                task.status = "completed"
                task.progress = 1.0
                task.output_path = str(output)
                self.conversion_finished.emit(task.id, True)
            except Exception as e:
                task.status = "failed"
                task.error = str(e)
                self.conversion_finished.emit(task.id, False)
            finally:
                self.tasks_changed.emit()

        thread = threading.Thread(target=run_in_thread, daemon=True)
        thread.start()
