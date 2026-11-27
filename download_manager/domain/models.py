from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import uuid4


class DownloadState(Enum):
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SCHEDULED = "scheduled"


@dataclass(frozen=True)
class DownloadItem:
    id: str = field(default_factory=lambda: str(uuid4()))
    url: str = ""
    destination: Path | None = None
    state: DownloadState = DownloadState.QUEUED
    total_size: int = 0
    downloaded: int = 0
    speed: float = 0.0
    eta_seconds: float = 0.0
    error: str | None = None
    priority: int = 0
    retry_count: int = 0
    max_retries: int = 3
    created_at: datetime = field(default_factory=datetime.now)
    scheduled_at: datetime | None = None
    category: str = "General"
    media_format: str = ""
    convert_profile: str = ""
    convert_quality: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def progress(self) -> float:
        if self.total_size == 0:
            return 0.0
        return min(1.0, self.downloaded / self.total_size)

    def with_progress(self, downloaded: int, total: int, speed: float) -> DownloadItem:
        return self.__class__(
            **{**self.__dict__, "downloaded": downloaded, "total_size": total, "speed": speed}
        )

    def with_state(self, state: DownloadState) -> DownloadItem:
        return self.__class__(**{**self.__dict__, "state": state})

    def with_error(self, error: str) -> DownloadItem:
        return self.__class__(**{**self.__dict__, "state": DownloadState.FAILED, "error": error})

    def with_destination(self, destination: Path) -> DownloadItem:
        return self.__class__(**{**self.__dict__, "destination": destination})

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "url": self.url,
            "destination": str(self.destination) if self.destination else "",
            "state": self.state.value,
            "total_size": self.total_size,
            "downloaded": self.downloaded,
            "speed": self.speed,
            "eta_seconds": self.eta_seconds,
            "error": self.error or "",
            "priority": self.priority,
            "retry_count": self.retry_count,
            "max_retries": self.max_retries,
            "created_at": self.created_at.isoformat(),
            "scheduled_at": self.scheduled_at.isoformat() if self.scheduled_at else None,
            "category": self.category,
            "media_format": self.media_format,
            "convert_profile": self.convert_profile,
            "convert_quality": self.convert_quality,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DownloadItem:
        return cls(
            id=data.get("id", str(uuid4())),
            url=data.get("url", ""),
            destination=Path(data["destination"]) if data.get("destination") else None,
            state=DownloadState(data.get("state", "queued")),
            total_size=data.get("total_size", 0),
            downloaded=data.get("downloaded", 0),
            speed=data.get("speed", 0.0),
            eta_seconds=data.get("eta_seconds", 0.0),
            error=data.get("error"),
            priority=data.get("priority", 0),
            retry_count=data.get("retry_count", 0),
            max_retries=data.get("max_retries", 3),
            created_at=datetime.fromisoformat(data["created_at"])
            if data.get("created_at")
            else datetime.now(),
            scheduled_at=datetime.fromisoformat(data["scheduled_at"])
            if data.get("scheduled_at")
            else None,
            category=data.get("category", "General"),
            media_format=data.get("media_format", ""),
            convert_profile=data.get("convert_profile", ""),
            convert_quality=data.get("convert_quality", ""),
            metadata=data.get("metadata", {}),
        )
