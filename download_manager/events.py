from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, TypeVar

from .structured_logging import get_logger

logger = get_logger(__name__)

T = TypeVar("T")


@dataclass
class DomainEvent:
    """Base class for all domain events."""

    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    event_type: str = ""
    timestamp: datetime = field(default_factory=datetime.utcnow)
    correlation_id: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.event_type:
            self.event_type = self.__class__.__name__


# Download events
@dataclass
class DownloadStarted(DomainEvent):
    url: str = ""
    destination: str = ""
    download_id: str = ""
    workers: int = 1


@dataclass
class DownloadProgress(DomainEvent):
    url: str = ""
    download_id: str = ""
    downloaded: int = 0
    total: int = 0
    speed: float = 0.0


@dataclass
class DownloadCompleted(DomainEvent):
    url: str = ""
    destination: str = ""
    download_id: str = ""
    duration: float = 0.0
    size: int = 0


@dataclass
class DownloadFailed(DomainEvent):
    url: str = ""
    download_id: str = ""
    error: str = ""
    retryable: bool = False
    attempt: int = 1


@dataclass
class DownloadPaused(DomainEvent):
    url: str = ""
    download_id: str = ""
    reason: str = "user_requested"


@dataclass
class DownloadResumed(DomainEvent):
    url: str = ""
    download_id: str = ""


# Queue events
@dataclass
class QueueItemAdded(DomainEvent):
    url: str = ""
    item_id: str = ""
    priority: int = 0


@dataclass
class QueueItemRemoved(DomainEvent):
    item_id: str = ""
    reason: str = ""


@dataclass
class QueueStarted(DomainEvent):
    item_count: int = 0


@dataclass
class QueueCompleted(DomainEvent):
    succeeded: int = 0
    failed: int = 0


# Conversion events
@dataclass
class ConversionStarted(DomainEvent):
    source: str = ""
    profile: str = ""
    task_id: str = ""


@dataclass
class ConversionCompleted(DomainEvent):
    source: str = ""
    target: str = ""
    profile: str = ""
    task_id: str = ""
    duration: float = 0.0


@dataclass
class ConversionFailed(DomainEvent):
    source: str = ""
    profile: str = ""
    task_id: str = ""
    error: str = ""


# Extraction events
@dataclass
class ExtractionStarted(DomainEvent):
    url: str = ""
    extractor: str = ""
    download_id: str = ""


@dataclass
class ExtractionCompleted(DomainEvent):
    url: str = ""
    destination: str = ""
    download_id: str = ""
    duration: float = 0.0


@dataclass
class ExtractionFailed(DomainEvent):
    url: str = ""
    download_id: str = ""
    error: str = ""
    retryable: bool = False


# Event handler types
EventHandler = Callable[[DomainEvent], Any]
AsyncEventHandler = Callable[[DomainEvent], Awaitable[Any]]


class EventBus:
    """Event bus for publishing and subscribing to domain events."""

    def __init__(self):
        self._sync_handlers: dict[str, list[EventHandler]] = defaultdict(list)
        self._async_handlers: dict[str, list[AsyncEventHandler]] = defaultdict(list)
        self._global_handlers: list[EventHandler] = []
        self._global_async_handlers: list[AsyncEventHandler] = []
        self._event_history: list[DomainEvent] = []
        self._max_history = 1000

    def subscribe(self, event_type: str, handler: EventHandler) -> None:
        """Subscribe a synchronous handler to an event type."""
        self._sync_handlers[event_type].append(handler)

    def subscribe_async(self, event_type: str, handler: AsyncEventHandler) -> None:
        """Subscribe an asynchronous handler to an event type."""
        self._async_handlers[event_type].append(handler)

    def subscribe_all(self, handler: EventHandler) -> None:
        """Subscribe a handler to all events."""
        self._global_handlers.append(handler)

    def subscribe_all_async(self, handler: AsyncEventHandler) -> None:
        """Subscribe an async handler to all events."""
        self._global_async_handlers.append(handler)

    def unsubscribe(self, event_type: str, handler: EventHandler) -> bool:
        """Unsubscribe a handler from an event type."""
        if event_type in self._sync_handlers:
            try:
                self._sync_handlers[event_type].remove(handler)
                return True
            except ValueError:
                pass
        return False

    def publish(self, event: DomainEvent) -> None:
        """Publish an event to all subscribers (synchronous)."""
        self._add_to_history(event)

        # Call global handlers
        for handler in self._global_handlers:
            try:
                handler(event)
            except Exception as e:
                logger.error(f"Global handler error: {e}", event_type=event.event_type)

        # Call type-specific handlers
        for handler in self._sync_handlers.get(event.event_type, []):
            try:
                handler(event)
            except Exception as e:
                logger.error(
                    f"Handler error: {e}", event_type=event.event_type, handler=handler.__name__
                )

    async def publish_async(self, event: DomainEvent) -> None:
        """Publish an event to all subscribers (asynchronous)."""
        self._add_to_history(event)

        # Call global async handlers
        for handler in self._global_async_handlers:
            try:
                await handler(event)
            except Exception as e:
                logger.error(f"Global async handler error: {e}", event_type=event.event_type)

        # Call type-specific async handlers
        for handler in self._async_handlers.get(event.event_type, []):
            try:
                await handler(event)
            except Exception as e:
                logger.error(
                    f"Async handler error: {e}",
                    event_type=event.event_type,
                    handler=handler.__name__,
                )

        # Also call sync handlers for compatibility
        self.publish(event)

    def publish_and_wait(self, event: DomainEvent) -> list[Any]:
        """Publish event and wait for all async handlers to complete."""
        results = []

        # Run sync handlers
        for handler in self._global_handlers:
            try:
                results.append(handler(event))
            except Exception as e:
                logger.error(f"Global handler error: {e}")

        for handler in self._sync_handlers.get(event.event_type, []):
            try:
                results.append(handler(event))
            except Exception as e:
                logger.error(f"Handler error: {e}")

        return results

    def _add_to_history(self, event: DomainEvent) -> None:
        self._event_history.append(event)
        if len(self._event_history) > self._max_history:
            self._event_history.pop(0)

    def get_history(self, event_type: str | None = None, limit: int = 100) -> list[DomainEvent]:
        """Get recent event history."""
        events = self._event_history
        if event_type:
            events = [e for e in events if e.event_type == event_type]
        return events[-limit:]

    def clear_history(self) -> None:
        self._event_history.clear()


# Global event bus
_event_bus: EventBus | None = None


def get_event_bus() -> EventBus:
    global _event_bus
    if _event_bus is None:
        _event_bus = EventBus()
    return _event_bus


# Decorator for event handlers
def event_handler(event_type: str):
    """Decorator to register an event handler."""

    def decorator(func: EventHandler) -> EventHandler:
        get_event_bus().subscribe(event_type, func)
        return func

    return decorator


def async_event_handler(event_type: str):
    """Decorator to register an async event handler."""

    def decorator(func: AsyncEventHandler) -> AsyncEventHandler:
        get_event_bus().subscribe_async(event_type, func)
        return func

    return decorator
