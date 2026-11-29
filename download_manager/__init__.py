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

"""Download Manager package."""

from .__version__ import __version__
from .auto_start import AutoStartManager
from .checksum import ChecksumVerifier, calculate_checksum, verify_checksum
from .config_loader import ConfigLoader
from .config_manager import ConfigManager, load_config, save_config
from .config_models import DownloadConfig
from .core import CancelToken
from .di import ServiceContainer, get_container, set_container
from .domain import DownloadItem, DownloadState
from .download_manager import DownloadManager
from .events import (
    ConversionCompleted,
    ConversionFailed,
    ConversionStarted,
    DomainEvent,
    DownloadCompleted,
    DownloadFailed,
    DownloadPaused,
    DownloadProgress,
    DownloadResumed,
    DownloadStarted,
    EventBus,
    ExtractionCompleted,
    ExtractionFailed,
    ExtractionStarted,
    QueueCompleted,
    QueueItemAdded,
    QueueItemRemoved,
    QueueStarted,
    async_event_handler,
    event_handler,
    get_event_bus,
)
from .exceptions import (
    AureliaError,
    CancelledError,
    ConfigurationError,
    ConversionError,
    DownloadError,
    ExtractionError,
    HTTPError,
    NetworkError,
    QueueError,
    SchedulerError,
    ValidationError,
    WatermarkError,
)
from .health import (
    HealthChecker,
    HealthCheckResult,
    HealthReport,
    HealthStatus,
    get_health_checker,
)
from .http_client import DomainRateLimiter, HTTPClient, HTTPClientPool
from .import_export import (
    export_queue,
    export_queue_csv,
    export_queue_html,
    export_queue_json,
    import_queue,
    import_queue_csv,
    import_queue_json,
)
from .models import DownloadQueue, DownloadStatus
from .observability import StructuredLogger
from .plugin_manager import PluginInterface, PluginManager
from .protocols import (
    ConverterProtocol,
    FormatChoice,
    FormatProbeResult,
    FormatProberProtocol,
    HttpDownloaderProtocol,
    ManifestDownloaderProtocol,
    MediaExtractorProtocol,
    QueueStorageProtocol,
    SchedulerProtocol,
    WatermarkServiceProtocol,
)
from .scheduler import (
    BandwidthScheduler,
    DownloadScheduler,
    ScheduledDownload,
    SmartQueueManager,
)
from .security import (
    InputSanitizer,
    RateLimiter,
    SecurityError,
    SecurityValidator,
    apply_security_headers,
)
from .services import (
    ConversionService,
    FormatProber,
    HttpDownloader,
    ManifestDownloader,
    MediaExtractor,
    SchedulerService,
    WatermarkService,
)
from .structured_logging import (
    LogContext,
    correlation_context,
    get_logger,
    setup_logging,
)
from .watermark_remover import WatermarkConfig, WatermarkRemover
from .webhook import NotificationEvent, NotificationManager, WebhookConfig, WebhookManager

__all__ = [
    # Version
    "__version__",
    # Core
    "CancelToken",
    "DownloadManager",
    "DownloadQueue",
    "DownloadStatus",
    "ServiceContainer",
    "get_container",
    "set_container",
    # Config
    "ConfigManager",
    "ConfigLoader",
    "DownloadConfig",
    "load_config",
    "save_config",
    # Domain
    "DownloadItem",
    "DownloadState",
    # Events
    "ConversionCompleted",
    "ConversionFailed",
    "ConversionStarted",
    "DomainEvent",
    "DownloadCompleted",
    "DownloadFailed",
    "DownloadPaused",
    "DownloadProgress",
    "DownloadResumed",
    "DownloadStarted",
    "EventBus",
    "ExtractionCompleted",
    "ExtractionFailed",
    "ExtractionStarted",
    "QueueCompleted",
    "QueueItemAdded",
    "QueueItemRemoved",
    "QueueStarted",
    "async_event_handler",
    "event_handler",
    "get_event_bus",
    # Protocols
    "HttpDownloaderProtocol",
    "MediaExtractorProtocol",
    "ManifestDownloaderProtocol",
    "FormatProberProtocol",
    "ConverterProtocol",
    "WatermarkServiceProtocol",
    "QueueStorageProtocol",
    "SchedulerProtocol",
    "FormatProbeResult",
    "FormatChoice",
    # Services
    "HttpDownloader",
    "MediaExtractor",
    "ManifestDownloader",
    "FormatProber",
    "ConversionService",
    "WatermarkService",
    "SchedulerService",
    # Exceptions
    "AureliaError",
    "DownloadError",
    "NetworkError",
    "HTTPError",
    "ValidationError",
    "ConversionError",
    "ExtractionError",
    "ConfigurationError",
    "CancelledError",
    "QueueError",
    "SchedulerError",
    "WatermarkError",
    # Observability
    "StructuredLogger",
    "LogContext",
    "correlation_context",
    "get_logger",
    "setup_logging",
    # HTTP
    "HTTPClient",
    "HTTPClientPool",
    "DomainRateLimiter",
    # Scheduler
    "BandwidthScheduler",
    "DownloadScheduler",
    "ScheduledDownload",
    "SmartQueueManager",
    # Auto-start
    "AutoStartManager",
    # Checksum
    "ChecksumVerifier",
    "calculate_checksum",
    "verify_checksum",
    # Health
    "HealthChecker",
    "HealthCheckResult",
    "HealthReport",
    "HealthStatus",
    "get_health_checker",
    # Import/Export
    "import_queue",
    "import_queue_csv",
    "import_queue_json",
    "export_queue",
    "export_queue_csv",
    "export_queue_html",
    "export_queue_json",
    # Plugins
    "PluginInterface",
    "PluginManager",
    # Watermark
    "WatermarkConfig",
    "WatermarkRemover",
    # Security
    "InputSanitizer",
    "RateLimiter",
    "SecurityError",
    "SecurityValidator",
    "apply_security_headers",
    # Webhook
    "NotificationEvent",
    "NotificationManager",
    "WebhookConfig",
    "WebhookManager",
]
