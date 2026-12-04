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

from __future__ import annotations

import argparse
import contextlib
import functools
import gc
import logging
import os
import sys
import threading
import time
import weakref
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

try:
    import shiboken6
except ImportError:  # pragma: no cover - shiboken6 is always present with PySide6
    shiboken6 = None  # type: ignore[assignment]

import qtawesome as qta  # type: ignore[import-untyped]
from PySide6.QtCore import (
    QDateTime,
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPropertyAnimation,
    QRunnable,
    QSettings,
    QSize,
    Qt,
    QThread,
    QThreadPool,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QFontDatabase,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPalette,
    QPixmap,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsBlurEffect,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplashScreen,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTabBar,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from download_manager.__version__ import __version__
from download_manager.browser_setup import bridge_is_running, start_background_bridge
from download_manager.capture_inbox import drain_captures, touch_heartbeat
from download_manager.capture_registry import CaptureRegistry
from download_manager.categories import category_for_url
from download_manager.config import (
    DEFAULT_DOWNLOAD_DIRECTORY,
    DEFAULT_YT_DLP_BUFFER_SIZE,
    DEFAULT_YT_DLP_CONCURRENT_FRAGMENTS,
    DEFAULT_YT_DLP_HTTP_CHUNK_SIZE,
    DEFAULT_YT_DLP_RETRIES,
    ensure_download_directory,
    ensure_queue_path,
)
from download_manager.config_manager import ConfigManager
from download_manager.converter import MediaConverter, suggest_profiles
from download_manager.download_manager import DownloadManager
from download_manager.drop_zone import FloatingDropZone
from download_manager.duplicate_checker import (
    DuplicateResult,
    category_target_path,
    check_duplicate,
    next_renamed_path,
)
from download_manager.filename import filename_from_url, sanitize_filename
from download_manager.i18n import set_language, tr
from download_manager.models import DownloadQueue, DownloadStatus
from download_manager.progress import format_bytes, format_eta, format_speed_full
from download_manager.single_instance import SingleInstanceGuard
from download_manager.sound_notifier import CompletionSoundNotifier
from download_manager.ui.about_dialog import LicenseDialog
from download_manager.ui.bridge_coordinator import BridgeCoordinator
from download_manager.ui.convert_dialog import ConvertDialog
from download_manager.ui.converter_widget import MediaConverterWidget
from download_manager.ui.details_panel import DownloadDetailsPanel
from download_manager.ui.download_confirmation_dialog import DownloadConfirmationDialog
from download_manager.ui.download_dialog import DownloadDialog
from download_manager.ui.download_row import DownloadRow
from download_manager.ui.duplicate_dialog import DuplicateWarningDialog
from download_manager.ui.format_dialog import FormatPickerDialog, FormatProbingDialog
from download_manager.ui.motion import fade_in, press_feedback
from download_manager.ui.onboarding_dialog import OnboardingDialog
from download_manager.ui.playlist_dialog import PlaylistDialog
from download_manager.ui.probe_coordinator import ProbeCoordinator
from download_manager.ui.scheduler_dialog import SchedulerDialog
from download_manager.ui.settings_dialog import SettingsDialog
from download_manager.ui.setup_dialog import SetupDialog
from download_manager.ui.shutdown_dialog import ShutdownCountdownDialog
from download_manager.ui.theme import (
    DURATION_FAST,
    SCALE_EPSILON,
    Mode,
    ScrollBarFadeController,
    asset_path,
    build_stylesheet,
    current_theme,
    icon_path,
    scale,
    scale_factor,
    scale_factor_for,
    set_scale_factor,
    set_theme,
)
from download_manager.ui.update_coordinator import UpdateCoordinator
from download_manager.url_validation import validate_url
from download_manager.usage_stats import UsageStore

logger = logging.getLogger(__name__)

# ``_format_eta`` now lives in download_manager.progress as format_eta().
_format_eta = format_eta

# ---------------------------------------------------------------------------
# Queue filter / sort vocabulary
# ---------------------------------------------------------------------------

FILTER_ALL = "all"
FILTER_ACTIVE = "active"
FILTER_QUEUED = "queued"
FILTER_COMPLETE = "complete"
FILTER_FAILED = "failed"


class QueueFilterTabBar(QTabBar):
    """Keep the Completed filter pill wide enough for its full label."""

    def tabSizeHint(self, index: int) -> QSize:
        size = super().tabSizeHint(index)
        if self.tabData(index) == FILTER_COMPLETE:
            size.setWidth(max(size.width(), scale(78)))
        return size


SORT_PRIORITY = "priority"
SORT_NAME = "name"
SORT_SIZE = "size"
SORT_PROGRESS = "progress"
SORT_DATE = "date"

CATEGORY_OPTIONS = (
    ("", "category.all"),
    ("Video", "category.videos"),
    ("Music", "category.audio"),
    ("Documents", "category.documents"),
    ("Compressed", "category.archives"),
    ("Programs", "category.software"),
    ("Images", "category.images"),
    ("General", "category.other"),
)
CATEGORY_LABEL_KEYS = dict(CATEGORY_OPTIONS)


def matches_filter(item: DownloadStatus, filter_key: str) -> bool:
    """Return whether *item* passes the queue's status filter."""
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
    """Order queue items for display.

    ``SORT_PRIORITY`` keeps the queue's own priority-then-age ordering, so it is
    the default. Every other key sorts ascending unless *descending* is set. The
    age pass runs first and is stable, so items sharing a key keep queue order.
    """
    if sort_key == SORT_PRIORITY:
        return sorted(items, key=lambda item: (-int(item.priority), float(item.created_at)))

    ordered = sorted(items, key=lambda item: float(item.created_at))
    if sort_key == SORT_NAME:
        ordered.sort(key=lambda item: filename_from_url(item.url).lower(), reverse=descending)
    elif sort_key == SORT_SIZE:
        ordered.sort(key=lambda item: int(item.total_size), reverse=descending)
    elif sort_key == SORT_PROGRESS:
        ordered.sort(key=lambda item: float(item.percent_complete), reverse=descending)
    return ordered


# ---------------------------------------------------------------------------
# Responsive breakpoints (logical, unscaled pixels)
# ---------------------------------------------------------------------------
# Three enterprise tiers:
#   1. Large Desktop / Ultrawide (width >= 1360): Full labels, all columns, DetailsCard 320px
#   2. Standard Laptop (1024 <= width < 1360): Compact padding, DetailsCard 270px, elided filenames
#   3. Compact / Half-Screen (width < 1024): Collapse DetailsCard, hide secondary columns, icon-only buttons

BP_MIN_WIDTH = 320
BP_MIN_HEIGHT = 240
BP_ICON_ONLY = 640
BP_COMPACT_ACTIONS = 1120
BP_CLIPBOARD = 480
BP_FILTER = 800
BP_SCHEDULE_WIDTH = 600
BP_SCHEDULE_HEIGHT = 460
BP_CLIPBOARD_HEIGHT = 420
BP_METRICS_HEADING = 600
BP_METRICS_HEIGHT = 520
BP_CATEGORY_FILTER = 1000

#: How often the window checks that the detached capture bridge is still
#: answering, and how patient that check is before counting the bridge as gone.
BRIDGE_WATCHDOG_INTERVAL_MS = 30_000
BRIDGE_PROBE_TIMEOUT_SECONDS = 2.0
#: Restart attempts allowed in a row before the watchdog stops trying. Each tick
#: is 30s, so three attempts cover a service that is slow to bind.
BRIDGE_RESTART_ATTEMPTS = 3

# Enterprise responsive breakpoints (logical pixels, compared against scaled width)
BP_LARGE_DESKTOP = 1360  # >= 1360: Full layout
BP_STANDARD_LAPTOP = 1024  # 1024-1359: Compact layout
BP_BIG_SCREEN = 2200  # >= 2200: Big screens / 4K TVs
# < 1024: Compact/half-screen layout

BP_COMPACT_WIDTH = 1024
BP_SORT = 900
BP_COMPACT_HEIGHT = 560
BP_TOOLBAR_MODIFY = 1500
BP_TOOLBAR_DEST = 900
BP_TOOLBAR_SECONDARY = 1800
BP_DETAILS_WIDTH = 1000
BP_DETAILS_HEIGHT = 560

#: Widest the details pane may grow before the queue loses useful room.
DETAILS_MAX_WIDTH = 360
DETAILS_MIN_WIDTH = 260


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------


class _FormatProbeWorker(QThread):
    """Reads the available renditions off the GUI thread.

    Probing is a yt-dlp network round-trip that regularly takes several seconds;
    doing it inline would freeze the window on every pasted link.
    """

    probed = Signal(str, str, dict)
    failed = Signal(str, str, str)

    def __init__(self, manager: DownloadManager, url: str, request_id: str) -> None:
        super().__init__()
        self._manager = manager
        self._url = url
        self._request_id = request_id

    @property
    def request_id(self) -> str:
        return self._request_id

    def run(self) -> None:
        try:
            self.probed.emit(self._url, self._request_id, self._manager.probe_formats(self._url))
        except Exception as exc:  # surfaced to the user, never fatal
            logger.debug("Format probe failed for %s: %s", self._url, exc)
            self.failed.emit(self._url, self._request_id, str(exc))


class _DownloadMetadataWorker(QThread):
    """Fetch HTTP metadata without blocking the main window."""

    probed = Signal(dict)
    failed = Signal(str)

    def __init__(self, manager: DownloadManager, url: str) -> None:
        super().__init__()
        self._manager = manager
        self._url = url

    def run(self) -> None:
        try:
            self.probed.emit(self._manager.probe_download_metadata(self._url))
        except Exception as exc:
            logger.info("Download metadata probe failed for %s: %s", self._url, exc)
            self.failed.emit(str(exc))


class _FormatConversionSignals(QObject):
    succeeded = Signal(str)
    failed = Signal(str)
    finished = Signal(object)


class _FormatConversionTask(QRunnable):
    """Convert a completed download without blocking Qt's GUI thread."""

    def __init__(self, source: Path, profile: str) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.source = source
        self.profile = profile
        self.signals = _FormatConversionSignals()

    def run(self) -> None:
        try:
            result = MediaConverter().run(self.source, self.profile)
        except Exception as exc:
            self.signals.failed.emit(str(exc))
        else:
            self.signals.succeeded.emit(str(result))
        finally:
            self.signals.finished.emit(self)


def _filename_for(status: DownloadStatus) -> str:
    """Best-effort display filename for a queue item."""
    if status.destination:
        return Path(status.destination).name
    return filename_from_url(status.url)


class DownloadWindow(QMainWindow):
    def __init__(self, queue_path: str | Path | None = None) -> None:
        super().__init__()
        # ``queue_path`` exists so tests can run against a scratch file instead
        # of the user's real queue, which is rewritten on every state change.
        self.config_manager = ConfigManager()
        self.queue = DownloadQueue(
            storage_path=ensure_queue_path(queue_path),
            duplicate_detection=bool(self.config_manager.get("download.duplicate_detection", True)),
        )
        self.database = self.queue.database
        self._first_run_tour_pending = not bool(
            self.database.get_setting("onboarding_completed", False)
        )
        self._completion_sound = CompletionSoundNotifier(self)
        warn_duplicates = self.database.get_setting("warn_duplicates")
        if warn_duplicates is None:
            warn_duplicates = bool(self.config_manager.get("download.duplicate_detection", True))
            self.database.set_setting("warn_duplicates", warn_duplicates)
        self._warn_duplicates = bool(warn_duplicates)
        self.queue.duplicate_detection = self._warn_duplicates
        self.queue.items = DownloadQueue.load_from_file(self.queue.storage_path).items
        download_config = self.config_manager.get_section("download")
        configured_directory = download_config.get("output_directory", "~/Downloads")
        output_directory = (
            DEFAULT_DOWNLOAD_DIRECTORY
            if not configured_directory or str(configured_directory) == "~/Downloads"
            else Path(str(configured_directory)).expanduser()
        )
        network_config = self.config_manager.get_section("network")
        self.manager = DownloadManager(
            output_dir=output_directory,
            workers=int(download_config.get("workers", 16)),
        )
        self.manager.max_concurrent_downloads = max(
            1,
            int(network_config.get("max_concurrent_downloads", 1024)),
        )
        self.manager.chunk_size = max(64 * 1024, int(download_config.get("chunk_size", 262144)))
        self.manager.yt_dlp_concurrent_fragments = int(
            download_config.get("yt_dlp_concurrent_fragments", DEFAULT_YT_DLP_CONCURRENT_FRAGMENTS)
        )
        self.manager.yt_dlp_buffer_size = int(
            download_config.get("yt_dlp_buffer_size", DEFAULT_YT_DLP_BUFFER_SIZE)
        )
        self.manager.yt_dlp_http_chunk_size = int(
            download_config.get("yt_dlp_http_chunk_size", DEFAULT_YT_DLP_HTTP_CHUNK_SIZE)
        )
        self.manager.yt_dlp_retries = int(
            download_config.get("yt_dlp_retries", DEFAULT_YT_DLP_RETRIES)
        )
        self.settings = QSettings("AditSoft Technologies Ltd.", "Aurelia Download Manager")
        configured_theme = str(self.config_manager.get("appearance.theme", "light") or "light")
        resolved_theme = (
            configured_theme if configured_theme in ("light", "dark", "system") else "light"
        )
        set_theme(cast(Mode, resolved_theme))
        self._clipboard_monitor_enabled = bool(
            self.settings.value("downloads/monitor_clipboard", False)
        )
        self.manager.set_max_download_speed(0)

        # Initialize language from config
        language = self.config_manager.get("appearance.language", "en")
        set_language(language)
        self.settings.setValue("appearance/language", language)

        self._runner_thread: threading.Thread | None = None
        self._forced_ready_status_ids: set[int] = set()
        self._shutting_down = False
        self._shutdown_prepared = False
        self._format_conversion_tasks: set[_FormatConversionTask] = set()
        self._download_popup: DownloadDialog | None = None
        self._notified_complete: set[int] = set()
        self._allow_close = False
        self._row_widgets: dict[int, DownloadRow] = {}
        self._selected_status: DownloadStatus | None = None
        self._search_text = ""
        self._status_filter = FILTER_ALL
        self._category_filter = ""
        self._sort_key = SORT_PRIORITY
        self._sort_descending = False
        self._narrow_details_active = False
        self._details_animation: QPropertyAnimation | None = None
        self._live_throughput = 0.0
        self._toast_until = 0.0
        self._capture_registry = CaptureRegistry()
        self._usage_store = UsageStore()
        self._update_tasks: set[object] = set()
        self._bridge_coordinator = BridgeCoordinator(self)
        self._probe_coordinator = ProbeCoordinator(self)
        self._update_coordinator = UpdateCoordinator(self)
        self._completion_action = str(self.config_manager.get("features.completion_action", "none"))
        self._completion_was_active = False
        self._scheduler_enabled = bool(self.config_manager.get("scheduler.enabled", False))
        self._scheduler_start = str(self.config_manager.get("scheduler.start_time", "01:00"))
        self._scheduler_stop = str(self.config_manager.get("scheduler.stop_time", "06:00"))
        self._scheduler_inside_window = False

        from download_manager.resources import resource_path

        icon_path_main = resource_path("Aurelia.ico")
        if not icon_path_main.is_file():
            icon_path_main = resource_path("download_manager", "assets", "download-manager.svg")
        self.setWindowIcon(QIcon(str(icon_path_main)))
        self.setWindowTitle(f"{tr('app.name')}  v{__version__}")

        self._build_ui()
        self._layout_debounce = QTimer(self)
        self._layout_debounce.setSingleShot(True)
        self._layout_debounce.timeout.connect(self._debounced_layout_update)
        self._pending_size = (self.width(), self.height())
        self._build_shortcuts()
        self.setStyleSheet(build_stylesheet())
        # Prime the responsive layout so the toolbar groups, details panel and
        # root card order match the initial window size.
        self._adjust_layout_for_size(self.width(), self.height())
        self._scrollbar_fade = ScrollBarFadeController(self)
        self._render_queue()
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.dataChanged.connect(self._on_clipboard_changed)

        # Initialize system tray
        from download_manager.system_tray import SystemTrayManager

        self._tray_manager = SystemTrayManager(QApplication.instance(), self)
        self._tray_manager.show()

        self._drop_zone: FloatingDropZone | None = None

        self._sync_auto_start()
        self._check_interrupted_downloads()

        # Resuming interrupted downloads is opt-in: a launch that restarts every
        # half-finished transfer from last week surprises nobody. The button in
        # the toolbar still offers it on demand.
        if self._auto_resume_incomplete():
            self.resume_unfinished_downloads()

        # Keep overlapping probes alive, but only display the newest response.
        self._probe_worker: _FormatProbeWorker | None = None
        self._probe_workers: dict[str, _FormatProbeWorker] = {}
        # Strong references that keep every in-flight probe alive until it
        # finishes, so a worker is never garbage-collected mid-request.
        self._active_workers: list[QObject] = []
        self._probing_dialog: FormatProbingDialog | None = None
        self._probe_url: str = ""
        self._probe_request_id = 0
        self._probe_scheduled_at: float = 0.0
        self._probe_dismissed: bool = False
        self._metadata_worker: _DownloadMetadataWorker | None = None
        self._pending_confirmation: dict[str, object] | None = None
        self._confirmation_blur_effect: QGraphicsBlurEffect | None = None
        self._confirmation_blur_animation: QPropertyAnimation | None = None

    def _check_bridge_alive(self) -> None:
        """Restart the capture bridge if it stopped answering."""
        self._bridge_coordinator.check_bridge_alive()

    def _ensure_bridge(self) -> None:
        self._bridge_coordinator.ensure_bridge()

    def _bridge_is_running(self, timeout: float = 1.0) -> bool:
        return bridge_is_running(timeout=timeout)

    def _refresh_browser_bridge_status(self) -> None:
        browser_widget = getattr(self, "browser_widget", None)
        if browser_widget is not None:
            browser_widget.set_bridge_status(self._bridge_is_running())

    def _start_browser_bridge_from_page(self) -> None:
        try:
            self._start_background_bridge()
        except OSError as exc:
            logger.warning("Could not start browser bridge from its page: %s", exc)
        QTimer.singleShot(500, self._refresh_browser_bridge_status)

    def _start_background_bridge(self) -> None:
        start_background_bridge()

    def _get_dialog_dir(self) -> Path:
        """Get the dialog requests directory (mirrors capture_inbox.dialog_dir)."""
        return self._bridge_coordinator.dialog_dir()

    def _on_dialog_request(self, path: str) -> None:
        """Handle immediate dialog requests from the browser extension."""
        self._bridge_coordinator.on_dialog_request(path)

    def _show_dialog_request_dialog(self, request: object) -> None:
        """Show DownloadConfirmationDialog pre-populated with the selected format."""
        self._bridge_coordinator.show_dialog_request_dialog(request)

    def _sync_auto_start(self) -> None:
        """Reconcile the OS auto-start registration with the config file.

        ``features.auto_start`` was historically a dead key: nothing read it, so
        toggling it did nothing. The config is now authoritative -- whatever it
        says is applied to the HKCU Run entry on every start.
        """
        try:
            from download_manager.auto_start import AutoStartManager

            wanted = bool(self.config_manager.get("features.auto_start", False))
            manager = AutoStartManager()
            if wanted and not manager.is_enabled():
                manager.enable()
            elif not wanted and manager.is_enabled():
                manager.disable()
        except Exception as exc:  # never block startup on autostart problems
            logger.warning("Could not reconcile auto-start registration: %s", exc)

    def _build_sidebar_rail(self, parent_layout: QVBoxLayout) -> None:
        """Build a floating, glassy top bar with labelled navigation controls."""
        self.sidebar_rail = QFrame()
        self.sidebar_rail.setObjectName("TopNavBar")
        self.sidebar_rail.setFixedHeight(scale(56))
        self.sidebar_rail.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        sidebar_layout = QHBoxLayout(self.sidebar_rail)
        sidebar_layout.setContentsMargins(scale(24), 0, scale(24), 0)
        sidebar_layout.setSpacing(scale(8))

        self._build_sidebar_header(sidebar_layout)
        sidebar_layout.addStretch(1)
        self._build_sidebar_navigation(sidebar_layout)
        sidebar_layout.addStretch(1)
        self._build_sidebar_footer(sidebar_layout)

        parent_layout.addWidget(self.sidebar_rail)

    def _build_sidebar_header(self, parent_layout: QHBoxLayout) -> None:
        """Build the compact brand mark at the start of the top bar."""
        header_frame = QFrame()
        header_frame.setObjectName("sidebarBrand")
        header_frame.setFixedHeight(scale(40))
        header_frame.setFixedWidth(scale(220))
        header_layout = QHBoxLayout(header_frame)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(scale(8))
        self._sidebar_header_layout = header_layout

        # Crop the Aurelia mark from the bundled app icon to omit its wordmark.
        self.sidebar_brand_icon = QLabel()
        self.sidebar_brand_icon.setObjectName("sidebarBrandIcon")
        self.sidebar_brand_icon.setFixedSize(scale(48), scale(48))
        self.sidebar_brand_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_icon = QIcon(asset_path("aurelia.ico")).pixmap(scale(256), scale(256))
        brand_mark = brand_icon.copy(scale(16), 0, scale(224), scale(180))
        self.sidebar_brand_icon.setPixmap(
            brand_mark.scaled(
                scale(48),
                scale(48),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        header_layout.addWidget(self.sidebar_brand_icon)

        # Keep the brand name and version badge on one visual line.
        brand_text_layout = QHBoxLayout()
        brand_text_layout.setSpacing(scale(8))
        brand_text_layout.setContentsMargins(0, 0, 0, 0)

        self.sidebar_brand_title = QLabel("Aurelia")
        self.sidebar_brand_title.setObjectName("sidebarBrandTitle")
        self.sidebar_brand_title.setFont(QFont("Segoe UI", scale(28), QFont.Weight.Bold))
        brand_text_layout.addWidget(self.sidebar_brand_title)

        self.sidebar_brand_version = QLabel("v1.0.0")
        self.sidebar_brand_version.setObjectName("sidebarBrandVersion")
        self.sidebar_brand_version.setFont(QFont("Segoe UI", scale(12), QFont.Weight.DemiBold))
        brand_text_layout.addWidget(self.sidebar_brand_version)
        self.sidebar_brand_text_layout = brand_text_layout

        header_layout.addLayout(brand_text_layout, 1)

        parent_layout.addWidget(header_frame)

    def _build_sidebar_navigation(self, parent_layout: QHBoxLayout) -> None:
        """Build fixed-size icon buttons for the top navigation bar."""
        nav_frame = QFrame()
        nav_frame.setObjectName("sidebarNav")
        nav_frame.setAccessibleName(tr("sidebar.section.workspace"))
        nav_layout = QHBoxLayout(nav_frame)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(scale(8))
        self._sidebar_nav_layout = nav_layout

        self.nav_buttons: dict[str, QPushButton] = {}
        self.nav_icon_labels: dict[str, QLabel] = {}
        self.nav_text_labels: dict[str, QLabel] = {}
        nav_items = (
            ("dashboard", "navigation.dashboard", "fa5s.th-large", "sidebar.section.workspace"),
            (
                "mediastudio",
                "navigation.media_studio",
                "fa5s.play-circle",
                "sidebar.section.workspace",
            ),
            (
                "browserbridge",
                "navigation.browser_bridge",
                "fa5s.globe",
                "sidebar.section.workspace",
            ),
            ("settings", "settings.title", "fa5s.cog", "sidebar.section.preferences"),
        )

        for nav_id, label_key, icon_name, section_key in nav_items:
            label = tr(label_key)
            btn = QPushButton()
            btn.setObjectName(f"nav{nav_id.capitalize()}")
            btn.setProperty("class", "sidebarNavItem")
            btn.setCheckable(True)
            btn.setFixedHeight(scale(52))
            btn.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setAccessibleName(label)
            btn.setAccessibleDescription(tr(section_key))
            btn.setToolTip(label)

            btn_layout = QHBoxLayout(btn)
            btn_layout.setContentsMargins(scale(14), 0, scale(14), 0)
            btn_layout.setSpacing(scale(8))

            icon_label = QLabel()
            icon_label.setObjectName("sidebarNavIcon")
            icon_label.setProperty("icon_name", icon_name)
            icon_label.setProperty("active", nav_id == "dashboard")
            icon_label.setFixedSize(scale(18), scale(18))
            icon_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            icon_color = "#1D4ED8" if nav_id == "dashboard" else "#526172"
            icon_label.setPixmap(qta.icon(icon_name, color=icon_color).pixmap(scale(18), scale(18)))
            icon_label.hide()
            btn_layout.addWidget(icon_label)
            self.nav_icon_labels[nav_id] = icon_label

            text_label = QLabel(label)
            text_label.setObjectName("sidebarNavText")
            text_label.setProperty("class", "sidebarNavText")
            text_label.setProperty("active", nav_id == "dashboard")
            text_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            btn_layout.addWidget(text_label)
            self.nav_text_labels[nav_id] = text_label

            btn.setProperty("nav_id", nav_id)
            btn.clicked.connect(lambda _checked=False, nid=nav_id: self._on_nav_clicked(nid))
            press_feedback(btn)
            self.nav_buttons[nav_id] = btn
            nav_layout.addWidget(btn)

        # Set Dashboard as default active
        self.nav_buttons["dashboard"].setChecked(True)
        self.nav_buttons["dashboard"].setProperty("selected", True)
        self.nav_buttons["dashboard"].style().unpolish(self.nav_buttons["dashboard"])
        self.nav_buttons["dashboard"].style().polish(self.nav_buttons["dashboard"])
        self.downloads_nav_button = self.nav_buttons["dashboard"]
        self.converter_nav_button = self.nav_buttons["mediastudio"]

        parent_layout.addWidget(nav_frame)

    def _build_sidebar_footer(self, parent_layout: QHBoxLayout) -> None:
        """Place the floating drop-zone toggle at the end of the top bar."""
        footer_frame = QFrame()
        footer_frame.setObjectName("sidebarBottom")
        footer_layout = QHBoxLayout(footer_frame)
        footer_layout.setContentsMargins(0, 0, 0, 0)
        footer_layout.setSpacing(0)
        self._sidebar_footer_layout = footer_layout

        # Divider line
        divider = QFrame()
        divider.hide()

        # Floating Drop Zone toggle with pill switch
        dropzone_frame = QFrame()
        dropzone_frame.setObjectName("sidebarDropZoneFrame")
        dropzone_layout = QHBoxLayout(dropzone_frame)
        dropzone_layout.setContentsMargins(0, 0, 0, 0)
        dropzone_layout.setSpacing(scale(8))
        self._sidebar_dropzone_layout = dropzone_layout

        self.sidebar_dropzone_label = QLabel(tr("sidebar.drop_zone"))
        self.sidebar_dropzone_label.setObjectName("sidebarDropZoneLabel")
        self.sidebar_dropzone_label.setFont(QFont("Segoe UI", scale(12), QFont.Weight.DemiBold))
        self.sidebar_dropzone_label.setWordWrap(False)
        self.sidebar_dropzone_label.setMinimumWidth(0)
        self.sidebar_dropzone_label.setToolTip(tr("sidebar.floating_drop_zone"))
        self.sidebar_dropzone_label.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        dropzone_layout.addWidget(self.sidebar_dropzone_label)

        # Pill switch (40x24) meets WCAG's minimum target-size requirement.
        self.sidebar_dropzone_toggle = QPushButton()
        self.sidebar_dropzone_toggle.setObjectName("sidebarDropZoneToggle")
        self.sidebar_dropzone_toggle.setFixedSize(scale(36), scale(20))
        self.sidebar_dropzone_toggle.setCheckable(True)
        self.sidebar_dropzone_toggle.setAccessibleName(tr("sidebar.floating_drop_zone"))
        self.sidebar_dropzone_toggle.setChecked(
            bool(self.database.get_setting("drop_zone_visible", False))
        )
        self.sidebar_dropzone_thumb = QLabel(self.sidebar_dropzone_toggle)
        self.sidebar_dropzone_thumb.setObjectName("sidebarDropZoneThumb")
        self.sidebar_dropzone_thumb.setFixedSize(scale(16), scale(16))
        self.sidebar_dropzone_thumb.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._sync_sidebar_dropzone_thumb(self.sidebar_dropzone_toggle.isChecked())
        self.sidebar_dropzone_toggle.toggled.connect(self._sync_sidebar_dropzone_thumb)
        dropzone_layout.addWidget(self.sidebar_dropzone_toggle, 0, Qt.AlignmentFlag.AlignRight)

        footer_layout.addWidget(dropzone_frame)

        engine_status = QFrame()
        engine_status.setObjectName("sidebarEngineStatus")
        engine_status_layout = QHBoxLayout(engine_status)
        engine_status_layout.setContentsMargins(0, 0, 0, 0)
        engine_status_layout.setSpacing(scale(6))
        self.sidebar_engine_status_dot = QLabel()
        self.sidebar_engine_status_dot.setObjectName("sidebarEngineStatusDot")
        self.sidebar_engine_status_dot.setFixedSize(scale(8), scale(8))
        engine_status_layout.addWidget(self.sidebar_engine_status_dot)
        self.sidebar_engine_status_text = QLabel("Engine Ready")
        self.sidebar_engine_status_text.setObjectName("sidebarEngineStatusText")
        self.sidebar_engine_status_text.setFont(QFont("Segoe UI", scale(12), QFont.Weight.DemiBold))
        engine_status_layout.addWidget(self.sidebar_engine_status_text)
        footer_layout.addSpacing(scale(18))
        footer_layout.addWidget(engine_status)

        parent_layout.addWidget(footer_frame)

    def _build_saas_workspace(self, parent_layout: QVBoxLayout) -> None:
        """Build the main workspace below the full-width top navigation."""
        self.main_workspace = QWidget()
        self.main_workspace.setObjectName("MainWorkspace")
        self.main_workspace.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )

        workspace_layout = QVBoxLayout(self.main_workspace)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(0)

        self.workspace_stack = QStackedWidget(self.main_workspace)
        self.workspace_stack.setObjectName("workspaceStack")
        self.dashboard_scroll = QScrollArea(self.workspace_stack)
        self.dashboard_scroll.setObjectName("DashboardScroll")
        self.dashboard_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.dashboard_scroll.setWidgetResizable(True)
        self.dashboard_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.queue_page = QWidget()
        self.queue_page.setObjectName("queuePage")
        self.queue_page.setMinimumWidth(0)
        self.queue_page.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.queue_page.setMinimumWidth(0)
        self._workspace_layout = QVBoxLayout(self.queue_page)
        self._workspace_layout.setContentsMargins(scale(18), scale(18), scale(24), scale(18))
        self._workspace_layout.setSpacing(scale(14))

        # Row 1: Page Title
        self._build_page_title(self._workspace_layout)

        # Row 2: Metrics Grid (4 cards)
        self._build_metrics_grid(self._workspace_layout)

        # Row 3: Unified URL Bar
        self._build_unified_url_bar(self._workspace_layout)

        # Row 4: Split Workspace (Queue Table + File Inspector)
        self._build_split_workspace(self._workspace_layout)

        self.dashboard_scroll.setWidget(self.queue_page)
        self.workspace_stack.addWidget(self.dashboard_scroll)
        workspace_layout.addWidget(self.workspace_stack)

        parent_layout.addWidget(self.main_workspace, 1)

    def _build_ui(self) -> None:
        """Build the SaaS dashboard shell used by the application."""
        self._legacy_layout = False
        central = QWidget()
        central.setObjectName("CentralCanvas")
        self.setCentralWidget(central)

        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self._build_sidebar_rail(root_layout)
        self._build_saas_workspace(root_layout)
        self.setMinimumSize(scale(BP_MIN_WIDTH), scale(BP_MIN_HEIGHT))
        self.resize(scale(1408), scale(800))

        self.header_title = QLabel(tr("app.name"), self)
        self.header_title.setObjectName("brandTitle")
        self.header_title.hide()
        self.title_label = self.header_title
        self.header_version = QLabel(f"v{__version__}", self)
        self.header_version.setObjectName("brandVersion")
        self.header_version.hide()
        self.brand_version_label = self.header_version

        self.overview_bar = self.metrics_container  # type: ignore[assignment]
        self.action_card = self.unified_url_card
        self.url_card = self.unified_url_card
        self.module_bar = self.sidebar_rail
        self._root_layout = root_layout  # type: ignore[assignment]
        self.drop_zone_button = self.sidebar_dropzone_toggle

        self.converter_widget = MediaConverterWidget(self.manager.output_dir)
        self.converter_widget.conversion_succeeded.connect(self._on_context_conversion_succeeded)

        self.settings_widget: Any = None
        try:
            from download_manager.ui.settings_widget import SettingsWidget

            self.settings_widget = SettingsWidget(self)
            self.settings_widget.save_requested.connect(self._save_settings)
            if hasattr(self.settings_widget, "settings_applied"):
                self.settings_widget.settings_applied.connect(self._apply_settings)
            if hasattr(self.settings_widget, "open_full_dialog_requested"):
                self.settings_widget.open_full_dialog_requested.connect(self.open_settings)
        except ImportError:
            pass

        self.browser_page: QWidget | None = None
        self.workspace_stack.addWidget(self.converter_widget)
        from download_manager.ui.browser_widget import BrowserWidget

        self.browser_widget = BrowserWidget(self)
        self.browser_widget.auto_capture_toggled.connect(self._set_auto_capture_enabled)
        self.browser_widget.clipboard_monitor_checkbox.toggled.connect(self._set_clipboard_monitor)
        self.browser_widget.guide_requested.connect(self.open_browser_guide)
        self.browser_widget.open_setup_requested.connect(self.open_browser_setup)
        self.browser_widget.open_settings_requested.connect(self._open_browser_capture_settings)
        self.browser_widget.bridge_start_requested.connect(self._start_browser_bridge_from_page)
        self.browser_widget.bridge_refresh_requested.connect(self._refresh_browser_bridge_status)
        capture_enabled, _ = self._capture_registry.get_capture_state()
        self.browser_widget.set_auto_capture_checked(capture_enabled)
        self.browser_widget.set_clipboard_monitor_checked(self._clipboard_monitor_enabled)
        self.browser_widget.set_capture_status(
            tr("browser.capture_enabled") if capture_enabled else tr("browser.capture_disabled"),
            capture_enabled,
        )
        self.browser_page = self.browser_widget
        self._refresh_browser_bridge_status()
        self.workspace_stack.addWidget(self.browser_page)
        if self.settings_widget is not None:
            self.workspace_stack.addWidget(self.settings_widget)
        else:
            settings_page = QLabel(tr("settings.title"))
            settings_page.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.workspace_stack.addWidget(settings_page)

        self.convert_button = QPushButton(tr("details.convert_button"))
        self.convert_button.setObjectName("convertButton")
        self.convert_button.setFixedHeight(scale(36))
        self.convert_button.setAccessibleDescription(tr("details.convert_button_hint"))
        self.convert_button.clicked.connect(self.open_convert_dialog)

        self.category_combo = QComboBox()
        self.category_combo.hide()
        for category, label_key in CATEGORY_OPTIONS:
            self.category_combo.addItem(tr(label_key), category)

        self.sort_combo = QComboBox()
        self.sort_combo.hide()
        for key in (SORT_PRIORITY, SORT_NAME, SORT_SIZE, SORT_PROGRESS, SORT_DATE):
            self.sort_combo.addItem(tr(f"sort.{key}"), key)

        self.top_search_field = self.search_field
        self.destination_label = QLabel(Path(self.manager.output_dir).name)
        self.destination_label.setObjectName("destinationLabel")
        self.destination_label.hide()

        self._build_menus()
        self.menuBar().setFixedHeight(0)

        # Hidden compatibility controls retained for public/menu integrations.
        self.import_button = QPushButton(tr("button.import_list"), self)
        self.import_button.setObjectName("importButton")
        self.import_button.hide()
        self.pause_button = QPushButton(tr("button.pause_all"), self)
        self.pause_button.setObjectName("pauseButton")
        self.pause_button.hide()
        self.resume_button = QPushButton(tr("button.resume_all"), self)
        self.resume_button.setObjectName("resumeButton")
        self.resume_button.hide()
        self.remove_button = QPushButton(tr("button.remove"), self)
        self.remove_button.setObjectName("removeButton")
        self.remove_button.hide()
        self._toolbar_separator = QFrame(self)
        self._toolbar_separator.setObjectName("toolbarSeparator")
        self._toolbar_separator.hide()
        self.schedule_checkbox = QCheckBox(self)
        self.schedule_checkbox.setObjectName("scheduleCheckbox")
        self.schedule_checkbox.hide()

        self._connect_new_ui_signals()

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self._refresh_running_queue)
        self.refresh_timer.start(400)

        # Debounce search input so a fast typist does not rebuild the queue on
        # every keystroke.
        self._search_debounce = QTimer(self)
        self._search_debounce.setSingleShot(True)
        self._search_debounce.timeout.connect(self._apply_queue_filters)

        self.status_bar = QStatusBar()
        self.status_bar.setFixedHeight(scale(28))
        self.status_bar.setObjectName("statusBar")
        self.setStatusBar(self.status_bar)
        self.total_items_label = QLabel("1 download • 0 active • 0 failed")
        self.total_items_label.setObjectName("totalItems")
        self.status_bar.addWidget(self.total_items_label)
        self.status_label = QLabel(tr("status.ready"))
        self.status_label.setObjectName("statusLabel")
        self.status_bar.addPermanentWidget(self.status_label)
        self.usage_label = QLabel()
        self.usage_label.setObjectName("usageCounter")
        self.usage_label.setText("Today 0 B • Total 0 B")
        self.metadata_probe_indicator = QProgressBar()
        self.metadata_probe_indicator.setObjectName("metadataProbeIndicator")
        self.metadata_probe_indicator.setRange(0, 0)
        self.metadata_probe_indicator.setTextVisible(False)
        self.metadata_probe_indicator.setFixedSize(scale(64), scale(8))
        self.metadata_probe_indicator.setAccessibleName(tr("confirmation.probing"))
        self.metadata_probe_indicator.hide()
        self.status_bar.addPermanentWidget(self.metadata_probe_indicator)
        self.status_bar.addPermanentWidget(self.usage_label)

        self.start_button = QPushButton(tr("button.start_all"), self)
        self.start_button.setObjectName("startButton")
        self.start_button.setIcon(QIcon(icon_path("download")))
        self.start_button.setFixedHeight(scale(38))
        self.start_button.setAccessibleName(tr("button.start_all"))
        self.start_button.setProperty("iconic", "true")
        self.start_button.setStyleSheet("min-height: 0px; padding: 0px;")
        self.start_button.clicked.connect(self.start_all_action)
        url_layout = self.unified_url_card.layout()
        if url_layout is not None:
            url_layout.addWidget(self.start_button)
        self.start_button.hide()

        self.overflow_button = QPushButton(self)
        self.overflow_button.setObjectName("overflowButton")
        self.overflow_button.setAccessibleName(tr("button.more_actions"))
        self.overflow_button.hide()

        self.completion_action_combo = QComboBox(self)
        for value, key in (
            ("none", "completion.none"),
            ("exit", "completion.exit"),
            ("sleep", "completion.sleep"),
            ("shutdown", "completion.shutdown"),
        ):
            self.completion_action_combo.addItem(tr(key), value)
        self.completion_action_combo.setCurrentIndex(
            max(0, self.completion_action_combo.findData(self._completion_action))
        )
        self.completion_action_combo.setAccessibleName(tr("completion.action"))
        self.completion_action_combo.currentIndexChanged.connect(self._set_completion_action)
        self.completion_action_combo.hide()

    def _build_page_title(self, parent_layout: QVBoxLayout) -> None:
        """Build the page title bar."""
        title_frame = QFrame()
        title_frame.setObjectName("pageTitleBar")
        title_frame.hide()
        title_layout = QHBoxLayout(title_frame)
        title_layout.setContentsMargins(0, 0, 0, 0)
        title_layout.setSpacing(scale(16))

        self.page_title = QLabel(tr("navigation.dashboard"))
        self.page_title.setObjectName("workspacePageTitle")
        title_layout.addWidget(self.page_title)
        title_layout.addStretch()

        # Add theme toggle to title bar
        self.theme_toggle_button = QPushButton()
        self.theme_toggle_button.setObjectName("themeToggleBtn")
        self.theme_toggle_button.setFixedSize(scale(36), scale(36))
        self.theme_toggle_button.setIcon(qta.icon("fa5s.sun", color="#526172", scale_factor=1.1))
        self.theme_toggle_button.setIconSize(QSize(scale(20), scale(20)))
        self.theme_toggle_button.setToolTip(tr("theme.toggle_tooltip"))
        self.theme_toggle_button.setAccessibleName(tr("theme.toggle_tooltip"))
        self.theme_toggle_button.clicked.connect(self._toggle_theme)
        self.theme_toggle_button.hide()
        title_layout.addWidget(self.theme_toggle_button)
        self.theme_toggle_button.hide()

        self.details_toggle_button = QPushButton()
        self.details_toggle_button.setObjectName("detailsToggle")
        self.details_toggle_button.setIcon(qta.icon("fa5s.info-circle", color="#526172"))
        self.details_toggle_button.setToolTip(tr("view.show_details"))
        self.details_toggle_button.setAccessibleName(tr("view.show_details"))
        self.details_toggle_button.setVisible(False)
        self.details_toggle_button.clicked.connect(self._toggle_narrow_details)
        title_layout.addWidget(self.details_toggle_button)

        parent_layout.addWidget(title_frame)

    def _build_metrics_grid(self, parent_layout: QVBoxLayout) -> None:
        """Build the horizontally laid-out metrics cards for the dashboard."""
        from download_manager.ui.dashboard_metrics import create_metric_cards

        self.metrics_container = QWidget()
        self.metrics_container.setObjectName("metricsContainer")
        metrics_layout = QGridLayout(self.metrics_container)
        metrics_layout.setContentsMargins(0, 0, 0, 0)
        metrics_layout.setHorizontalSpacing(scale(14))
        metrics_layout.setVerticalSpacing(scale(12))

        # The outer cards frame the two stacked operational metrics, matching
        # the dashboard's reference composition.
        (
            self.live_bandwidth_card,
            self.active_streams_card,
            self.queue_health_card,
            self.data_transferred_card,
        ) = create_metric_cards(self.metrics_container)
        window_ref = weakref.ref(self)
        self.data_transferred_card.set_sample_provider(
            lambda: window._live_throughput if (window := window_ref()) is not None else 0.0
        )

        metrics_layout.addWidget(self.live_bandwidth_card, 0, 0, 2, 1)
        metrics_layout.addWidget(self.active_streams_card, 0, 1)
        metrics_layout.addWidget(self.queue_health_card, 1, 1)
        metrics_layout.addWidget(self.data_transferred_card, 0, 2, 2, 2)

        metrics_layout.setColumnStretch(0, 3)
        metrics_layout.setColumnStretch(1, 3)
        metrics_layout.setColumnStretch(2, 2)
        metrics_layout.setColumnStretch(3, 2)
        metrics_layout.setRowMinimumHeight(0, scale(67))
        metrics_layout.setRowMinimumHeight(1, scale(67))

        self._metrics_layout = metrics_layout
        self._metrics_cards = [
            self.live_bandwidth_card,
            self.active_streams_card,
            self.queue_health_card,
            self.data_transferred_card,
        ]
        self._metrics_data = [
            ("bandwidth", "metrics.active", "0"),
            ("streams", "metrics.queued", "0"),
            ("queue_health", "metrics.complete", "0"),
            ("transferred", "metrics.throughput", "0.0 MB/s"),
        ]
        self._metrics_columns = 4

        parent_layout.addWidget(self.metrics_container)

    def _build_unified_url_bar(self, parent_layout: QVBoxLayout) -> None:
        """Build the unified URL bar card."""
        self.unified_url_card = QFrame()
        self.unified_url_card.setObjectName("UrlCard")
        self.unified_url_card.setFixedHeight(scale(56))
        url_layout = QHBoxLayout(self.unified_url_card)
        url_layout.setContentsMargins(scale(14), scale(10), scale(14), scale(10))
        url_layout.setSpacing(scale(12))

        # Leading link glyph
        url_label = QLabel()
        self.url_label = url_label
        url_label.setObjectName("urlLabel")
        url_label.setFont(QFont("Segoe UI", scale(13), QFont.Weight.Medium))
        url_label.setPixmap(qta.icon("fa5s.link", color="#64748B").pixmap(scale(16), scale(16)))
        url_label.setAccessibleName(tr("popup.url"))
        url_label.setFixedSize(scale(20), scale(20))
        url_layout.addWidget(url_label)

        # URL input field
        self.url_field = QLineEdit()
        self.url_field.setObjectName("urlField")
        self.url_field.setAccessibleName(tr("popup.url"))
        self.url_field.setPlaceholderText(tr("input.dashboard_url_placeholder"))
        self.url_field.setClearButtonEnabled(True)
        self.url_field.setFixedHeight(scale(36))
        self.url_field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        url_layout.addWidget(self.url_field, 1)

        # + New Download button (gradient primary)
        self.add_button = QPushButton(tr("button.new_download"))
        self.add_button.setObjectName("PrimaryBtn")
        self.add_button.setIcon(qta.icon("fa5s.plus", color="#FFFFFF", scale_factor=1.1))
        self.add_button.setIconSize(QSize(scale(16), scale(16)))
        self.add_button.setFixedHeight(scale(36))
        self.add_button.setMinimumWidth(scale(148))
        self.add_button.setAccessibleName(tr("button.queue_url"))
        self.add_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        url_layout.addWidget(self.add_button)

        self.schedule_time_input = QDateTimeEdit(QDateTime.currentDateTime().addSecs(300))
        self.schedule_time_input.setAccessibleName(tr("checkbox.start_later"))
        self.schedule_time_input.setVisible(False)
        url_layout.addWidget(self.schedule_time_input)

        parent_layout.addWidget(self.unified_url_card)

    def _build_split_workspace(self, parent_layout: QVBoxLayout) -> None:
        """Build the split workspace: Queue Table (72%) + File Inspector (28%)."""
        self.splitter = QSplitter()
        self.splitter.setObjectName("mainSplitter")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(scale(12))

        # Left: Queue Container with Table
        self.queue_container = QFrame()
        self.queue_container.setObjectName("QueueCard")
        queue_palette = self.queue_container.palette()
        queue_palette.setColor(QPalette.ColorRole.Window, QColor("#FFFFFF"))
        queue_palette.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
        queue_palette.setColor(QPalette.ColorRole.WindowText, QColor("#201F1D"))
        queue_palette.setColor(QPalette.ColorRole.Text, QColor("#201F1D"))
        self.queue_container.setPalette(queue_palette)
        self.queue_container.setAutoFillBackground(True)
        self.queue_container.setMinimumWidth(scale(400))
        self.queue_container.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        queue_layout = QVBoxLayout(self.queue_container)
        queue_layout.setContentsMargins(0, 0, 0, 0)
        queue_layout.setSpacing(0)

        # Table header with filter tabs and search
        self._build_queue_table_header(queue_layout)
        self._build_queue_column_header(queue_layout)

        # Queue table shell (kept for API compatibility); rows use the
        # existing QListWidget implementation to preserve row actions and tests.
        self.queue_table = QTableWidget()
        self.queue_table.setObjectName("queueTable")
        self.queue_table.setColumnCount(5)
        self.queue_table.setHorizontalHeaderLabels(["File", "Progress", "Status", "Speed", "ETA"])
        self.queue_table.setAlternatingRowColors(True)
        self.queue_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.queue_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.queue_table.setShowGrid(False)
        self.queue_table.verticalHeader().setVisible(False)
        self.queue_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.queue_table.customContextMenuRequested.connect(self._show_queue_context_menu)

        # Configure columns
        header = self.queue_table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)  # File
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)  # Progress
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)  # Status
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)  # Speed
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)  # ETA
        self.queue_table.setColumnWidth(1, scale(180))
        self.queue_table.setColumnWidth(2, scale(110))
        self.queue_table.setColumnWidth(3, scale(100))
        self.queue_table.setColumnWidth(4, scale(80))

        self.queue_table.hide()

        self.queue_list = QListWidget()
        self.queue_list.setObjectName("queueList")
        queue_list_palette = self.queue_list.palette()
        queue_list_palette.setColor(QPalette.ColorRole.Window, QColor("#FFFFFF"))
        queue_list_palette.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
        queue_list_palette.setColor(QPalette.ColorRole.WindowText, QColor("#201F1D"))
        queue_list_palette.setColor(QPalette.ColorRole.Text, QColor("#201F1D"))
        self.queue_list.setPalette(queue_list_palette)
        self.queue_list.setAutoFillBackground(True)
        self.queue_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.queue_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.queue_list.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.queue_list.customContextMenuRequested.connect(self._show_queue_context_menu)
        queue_layout.addWidget(self.queue_list, 1)

        # Empty state widget
        self.queue_empty_widget = QWidget()
        self.queue_empty_widget.setObjectName("queueEmptyState")
        empty_layout = QVBoxLayout(self.queue_empty_widget)
        empty_layout.setContentsMargins(scale(24), scale(24), scale(24), scale(24))
        empty_layout.setSpacing(scale(12))
        empty_layout.addStretch(1)
        self.queue_empty_icon = QLabel()
        self.queue_empty_icon.setObjectName("queueEmptyIcon")
        self.queue_empty_icon.setPixmap(
            qta.icon("fa5s.download", color="#2563EB").pixmap(scale(48), scale(48))
        )
        self.queue_empty_icon.setFixedSize(scale(56), scale(56))
        self.queue_empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.queue_empty_icon, 0, Qt.AlignmentFlag.AlignHCenter)
        self.queue_empty_label = QLabel(tr("queue.empty"))
        self.queue_empty_label.setObjectName("queueEmpty")
        self.queue_empty_label.setWordWrap(True)
        self.queue_empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.queue_empty_label)
        self.queue_empty_hint = QLabel(tr("queue.empty_hint"))
        self.queue_empty_hint.setObjectName("queueEmptyHint")
        self.queue_empty_hint.setWordWrap(True)
        self.queue_empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.queue_empty_hint)
        self.queue_empty_action = QPushButton(tr("button.queue_url"))
        self.queue_empty_action.setObjectName("queueEmptyAction")
        self.queue_empty_action.setProperty("class", "primaryAction")
        self.queue_empty_action.setIcon(
            qta.icon("fa5s.download", color="#FFFFFF", scale_factor=1.1)
        )
        self.queue_empty_action.setIconSize(QSize(scale(16), scale(16)))
        self.queue_empty_action.clicked.connect(self._handle_empty_state_action)
        empty_layout.addWidget(self.queue_empty_action, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch(1)

        self.queue_stack = QStackedWidget()
        self.queue_stack.setObjectName("queueStack")
        self.queue_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.queue_stack.addWidget(self.queue_list)
        self.queue_stack.addWidget(self.queue_empty_widget)
        queue_layout.addWidget(self.queue_stack)

        # Right: File Inspector (Details Panel)
        self.details_panel = DownloadDetailsPanel()
        self.details_panel.setObjectName("DetailsCard")
        details_palette = self.details_panel.palette()
        details_palette.setColor(QPalette.ColorRole.Window, QColor("#FFFFFF"))
        details_palette.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
        details_palette.setColor(QPalette.ColorRole.WindowText, QColor("#1F2937"))
        details_palette.setColor(QPalette.ColorRole.Text, QColor("#1F2937"))
        self.details_panel.setPalette(details_palette)
        self.details_panel.setAutoFillBackground(True)
        self.details_panel.setMinimumWidth(scale(255))
        self.details_panel.setMaximumWidth(scale(320))
        self.details_panel.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

        self.splitter.addWidget(self.queue_container)
        self.splitter.addWidget(self.details_panel)
        self.splitter.setStretchFactor(0, 72)
        self.splitter.setStretchFactor(1, 28)
        self.splitter.setSizes([scale(830), scale(320)])

        parent_layout.addWidget(self.splitter, 1)

        # Legacy aliases for test compatibility

    def _build_queue_table_header(self, parent_layout: QVBoxLayout) -> None:
        """Build the queue table header with filter tabs and search."""
        header_frame = QFrame()
        header_frame.setObjectName("queueTableHeader")
        header_frame.setAutoFillBackground(True)
        header_palette = header_frame.palette()
        header_palette.setColor(QPalette.ColorRole.Window, QColor("#FFFFFF"))
        header_palette.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
        header_frame.setPalette(header_palette)
        header_frame.setFixedHeight(scale(56))
        header_layout = QHBoxLayout(header_frame)
        header_layout.setContentsMargins(scale(16), 0, scale(16), 0)
        header_layout.setSpacing(scale(8))

        # Filter tabs (All, Active, Queued, Completed, Failed)
        self.filter_tabs = QueueFilterTabBar()
        self.filter_tabs.setObjectName("quickFilters")
        self.filter_tabs.setExpanding(False)
        self.filter_tabs.setUsesScrollButtons(False)
        self.filter_tabs.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.filter_tabs.setDrawBase(False)
        for key in (FILTER_ALL, FILTER_ACTIVE, FILTER_QUEUED, FILTER_COMPLETE, FILTER_FAILED):
            tab_index = self.filter_tabs.addTab(tr(f"filter.{key}"))
            self.filter_tabs.setTabData(tab_index, key)
        self.filter_tabs.updateGeometry()
        self.filter_tabs.setToolTip(tr("filter.tooltip"))
        self.compact_filter_combo = QComboBox()
        self.compact_filter_combo.setObjectName("compactFilterCombo")
        self.compact_filter_combo.setAccessibleName(tr("filter.tooltip"))
        self.compact_filter_combo.setToolTip(tr("filter.tooltip"))
        self.compact_filter_combo.setMinimumWidth(scale(88))
        self.compact_filter_combo.setMaximumWidth(scale(112))
        for key in (FILTER_ALL, FILTER_ACTIVE, FILTER_QUEUED, FILTER_COMPLETE, FILTER_FAILED):
            self.compact_filter_combo.addItem(tr(f"filter.{key}"), key)
        self.compact_filter_combo.hide()
        self.compact_filter_combo.currentIndexChanged.connect(self._select_compact_filter)
        self.filter_tabs.currentChanged.connect(self._sync_compact_filter)
        self.queue_table_title = QLabel("Downloads")
        self.queue_table_title.setObjectName("queueTableTitle")
        header_layout.addWidget(self.queue_table_title)
        header_layout.addWidget(self.filter_tabs)
        header_layout.addWidget(self.compact_filter_combo)

        header_layout.addStretch()

        # Search field
        self.search_field = QLineEdit()
        self.search_field.setObjectName("searchField")
        self.search_field.setAccessibleName(tr("search.tooltip"))
        self.search_field.setPlaceholderText("Search")
        self.search_field.setClearButtonEnabled(True)
        self.search_field.setToolTip(tr("search.tooltip"))
        self.search_field.setFixedHeight(scale(32))
        self.search_field.setFixedWidth(scale(195))
        self.search_field.addAction(
            qta.icon("fa5s.search", color="#526172"),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.search_field.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        header_layout.addWidget(self.search_field)

        parent_layout.addWidget(header_frame)

    def _build_queue_column_header(self, parent_layout: QVBoxLayout) -> None:
        """Build the five-column heading band above the live download rows."""
        header_frame = QFrame()
        header_frame.setObjectName("queueColumnHeader")
        header_frame.setAutoFillBackground(True)
        column_palette = header_frame.palette()
        column_palette.setColor(QPalette.ColorRole.Window, QColor("#FFFFFF"))
        column_palette.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
        header_frame.setPalette(column_palette)
        header_frame.setFixedHeight(scale(40))
        header_layout = QHBoxLayout(header_frame)
        header_layout.setContentsMargins(scale(20), 0, scale(20), 0)
        header_layout.setSpacing(0)

        for text, stretch, alignment, name in (
            ("Filename ^", 42, Qt.AlignmentFlag.AlignLeft, "queueColumnFile"),
            ("Progress", 23, Qt.AlignmentFlag.AlignLeft, "queueColumnProgress"),
            ("Status", 15, Qt.AlignmentFlag.AlignHCenter, "queueColumnStatus"),
            ("Speed", 11, Qt.AlignmentFlag.AlignHCenter, "queueColumnSpeed"),
            ("ETA", 9, Qt.AlignmentFlag.AlignHCenter, "queueColumnEta"),
        ):
            label = QLabel(text)
            label.setObjectName(name)
            label.setAlignment(alignment | Qt.AlignmentFlag.AlignVCenter)
            label.setAccessibleName(text.replace(" ^", ", ascending"))
            header_layout.addWidget(label, stretch)

        parent_layout.addWidget(header_frame)

    def _select_compact_filter(self, index: int) -> None:
        if index < 0:
            return
        filter_key = self.compact_filter_combo.itemData(index)
        for tab_index in range(self.filter_tabs.count()):
            if self.filter_tabs.tabData(tab_index) == filter_key:
                self.filter_tabs.setCurrentIndex(tab_index)
                return

    def _sync_compact_filter(self, tab_index: int) -> None:
        filter_key = self.filter_tabs.tabData(tab_index)
        combo_index = self.compact_filter_combo.findData(filter_key)
        if combo_index == self.compact_filter_combo.currentIndex():
            return
        self.compact_filter_combo.blockSignals(True)
        self.compact_filter_combo.setCurrentIndex(combo_index)
        self.compact_filter_combo.blockSignals(False)

    def _connect_new_ui_signals(self) -> None:
        """Connect signals for the new UI components."""
        self.add_button.clicked.connect(self.add_url_to_queue)
        self.url_field.returnPressed.connect(self.add_url_to_queue)
        self.search_field.textChanged.connect(self._on_search_changed)
        self.filter_tabs.currentChanged.connect(self._apply_queue_filters)
        self.category_combo.currentIndexChanged.connect(self._apply_queue_filters)
        self.sort_combo.currentIndexChanged.connect(self._apply_queue_filters)
        self.queue_list.itemSelectionChanged.connect(self._on_queue_selected)
        self.details_panel.open_folder_requested.connect(self.open_selected_folder)
        self.details_panel.open_file_requested.connect(self.open_selected_file)
        self.details_panel.pause_resume_requested.connect(self._toggle_selected_pause)
        self.details_panel.remove_requested.connect(self.remove_selected)
        # Sync sidebar dropzone toggle with header dropzone button
        self.drop_zone_button = self.sidebar_dropzone_toggle
        self.sidebar_dropzone_toggle.clicked.connect(self._toggle_drop_zone)

        # Nav button clicks
        for nav_id, btn in self.nav_buttons.items():
            btn.clicked.connect(lambda checked, nid=nav_id: self._on_nav_clicked(nid))

    def _sync_sidebar_dropzone_thumb(self, checked: bool) -> None:
        """Place the switch thumb at the selected end of its track."""
        x = self.sidebar_dropzone_toggle.width() - self.sidebar_dropzone_thumb.width() - scale(2)
        self.sidebar_dropzone_thumb.move(x if checked else scale(2), scale(2))

    def _on_nav_clicked(self, nav_id: str) -> None:
        """Handle sidebar navigation button clicks."""
        for nid, btn in self.nav_buttons.items():
            active = nid == nav_id
            btn.setChecked(active)
            btn.setProperty("selected", active)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            icon_label = self.nav_icon_labels[nid]
            icon_label.setProperty("active", active)
            icon_name = str(icon_label.property("icon_name"))
            icon_color = "#2563EB" if active else "#475569"
            icon_label.setPixmap(qta.icon(icon_name, color=icon_color).pixmap(scale(18), scale(18)))
            text_label = self.nav_text_labels[nid]
            text_label.setProperty("active", active)
            text_label.style().unpolish(text_label)
            text_label.style().polish(text_label)

        if nav_id == "dashboard":
            self.page_title.setText(tr("navigation.dashboard"))
        elif nav_id == "mediastudio":
            self.page_title.setText(tr("navigation.media_studio"))
        elif nav_id == "browserbridge":
            self.page_title.setText(tr("navigation.browser_bridge"))
        elif nav_id == "settings":
            self.page_title.setText(tr("settings.title"))

        page_map = {"dashboard": 0, "mediastudio": 1, "browserbridge": 2, "settings": 3}
        self.workspace_stack.setCurrentIndex(page_map.get(nav_id, 0))
        current = self.workspace_stack.currentWidget()
        if current is not None:
            self._page_transition_anim = fade_in(current, duration=DURATION_FAST)

    def _build_menus(self) -> None:
        """Build the menu bar from the same handlers the toolbar buttons use."""
        bar = self.menuBar()

        file_menu = bar.addMenu(tr("menu.file"))
        file_menu.addAction(tr("button.import_list"), self.import_urls)
        file_menu.addAction(tr("button.choose_folder"), self.choose_destination)
        file_menu.addSeparator()
        file_menu.addAction(tr("menu.quit"), self.quit_application)

        edit_menu = bar.addMenu(tr("menu.edit"))
        edit_menu.addAction(tr("menu.preferences"), self.open_settings)

        view_menu = bar.addMenu(tr("menu.view"))
        view_menu.addAction(tr("button.start_all"), self.start_all_action)
        view_menu.addAction(tr("button.pause_all"), self.pause_queue)
        view_menu.addAction(tr("button.resume_all"), self.resume_queue)
        view_menu.addSeparator()
        self._view_details_action = view_menu.addAction(
            tr("view.show_details"), self._toggle_narrow_details
        )
        self._theme_action = QAction(tr("theme.light_mode"), self)
        self._theme_action.setCheckable(True)
        self._theme_action.setChecked(current_theme() == "light")
        self._theme_action.setToolTip(tr("theme.toggle_tooltip"))
        self._theme_action.setShortcut(QKeySequence("Ctrl+Shift+T"))
        self._theme_action.toggled.connect(self._set_light_mode)
        view_menu.addAction(self._theme_action)
        view_menu.addAction(tr("button.clear_completed"), self.clear_completed)
        view_menu.addAction(tr("button.remove_failed"), self.remove_failed)
        self._drop_zone_action = view_menu.addAction(tr("drop_zone.show"), self._toggle_drop_zone)
        self._drop_zone_action.setCheckable(True)
        self._drop_zone_action.setChecked(
            bool(self.database.get_setting("drop_zone_visible", False))
        )
        view_menu.addAction(tr("button.clear_queue"), self.clear_queue)

        tools_menu = bar.addMenu(tr("menu.tools"))
        tools_menu.addAction(tr("button.retry_failed"), self.retry_failed)
        tools_menu.addAction(tr("button.resume_unfinished"), self.resume_unfinished_downloads)
        tools_menu.addSeparator()
        tools_menu.addAction("Site Grabber...", self.open_site_grabber)
        tools_menu.addAction("Batch Download...", self.open_batch_download)

        help_menu = bar.addMenu(tr("menu.help"))
        help_menu.addAction(tr("menu.check_updates"), self.check_updates)
        help_menu.addAction(tr("menu.about"), self.show_about)
        help_menu.addAction(tr("onboarding.replay"), self.replay_welcome_tour)

    def _add_shortcut(self, sequence: str, handler: object, description_key: str = "") -> QAction:
        action = QAction(self)
        action.setShortcut(QKeySequence(sequence))
        if description_key:
            action.setText(tr(description_key))
        if callable(handler):
            action.triggered.connect(handler)
        # Adding to the window rather than a widget keeps the shortcut working
        # regardless of which child currently holds focus.
        self.addAction(action)
        return action

    def _build_shortcuts(self) -> None:
        self._shortcut_actions = [
            self._add_shortcut("Ctrl+N", self._focus_url_field),
            self._add_shortcut("Ctrl+F", lambda: self.search_field.setFocus()),
            self._add_shortcut("Ctrl+B", self._toggle_narrow_details),
            self._add_shortcut("Ctrl+,", self.open_settings),
            self._add_shortcut("Ctrl+Q", self.quit_application),
            self._add_shortcut("Ctrl+R", self.retry_failed),
            self._add_shortcut("Ctrl+U", self.copy_selected_url),
            self._add_shortcut("Ctrl+O", self.open_selected_file),
            self._add_shortcut("Ctrl+Shift+O", self.open_selected_folder),
            self._add_shortcut("Delete", self.remove_selected),
        ]

    def _focus_url_field(self) -> None:
        self.url_field.setFocus()
        self.url_field.selectAll()

    def show_about(self) -> None:
        dialog = LicenseDialog(self, acceptance=False)
        dialog.exec()

    def replay_welcome_tour(self) -> None:
        self._first_run_tour_pending = False
        dialog = OnboardingDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.database.set_setting("onboarding_completed", True)

    def show_pending_first_run_tour(self) -> None:
        try:
            if self._first_run_tour_pending and self.isVisible():
                self.replay_welcome_tour()
        except RuntimeError:
            pass

    def show_from_tray(self) -> None:
        self.showNormal()
        self.activateWindow()
        _safe_raise(self)
        QTimer.singleShot(
            0,
            lambda: (
                self.show_pending_first_run_tour()
                if (shiboken6.isValid(self) if shiboken6 else True)
                else None
            ),
        )

    def resizeEvent(self, event: QResizeEvent) -> None:
        self._pending_size = (event.size().width(), event.size().height())
        self._layout_debounce.start(50)
        super().resizeEvent(event)

    def _debounced_layout_update(self) -> None:
        """Apply responsive layout changes after a brief debounce."""
        self._adjust_layout_for_size(*self._pending_size)

    def _adjust_layout_for_size(self, width: int, height: int | None = None) -> None:
        """Adapt details, metrics, and controls to the available viewport.

        Three enterprise responsive tiers (logical, scaled pixels):
        1. Large Desktop / Ultrawide (width >= 1360): Full button labels + icons, all table
           columns visible, DetailsCard at 320px width.
        2. Standard Laptop (1024 <= width < 1360): Full button labels with compact horizontal
           padding (10px), DetailsCard at 270px, Qt.ElideMiddle on long filenames.
        3. Compact / Half-Screen (width < 1024): Collapse DetailsCard (accessible via
           "Details" toggle button), hide secondary table columns (Category, ETA), and
           switch secondary toolbar buttons to compact icon + tooltip mode so zero buttons
           clip off-screen.
        """
        height = height if height is not None else self.height()
        very_short = height < 360

        # Determine responsive tier
        is_big_screen = width >= BP_BIG_SCREEN
        is_large_desktop = width >= BP_LARGE_DESKTOP and not is_big_screen
        is_standard_laptop = BP_STANDARD_LAPTOP <= width < BP_LARGE_DESKTOP

        show_overview = width >= BP_ICON_ONLY and not very_short
        if getattr(self, "_legacy_layout", False):
            if hasattr(self, "overview_bar"):
                self.overview_bar.setVisible(show_overview)
            if not show_overview:
                self.overview_bar.setFixedHeight(scale(52))
            if hasattr(self, "module_bar"):
                self.module_bar.setVisible(not very_short)
                self.module_bar.setFixedHeight(scale(44 if very_short else 60))
        if hasattr(self, "theme_toggle_button") and getattr(self, "_legacy_layout", False):
            self.theme_toggle_button.setVisible(width >= BP_ICON_ONLY)
        if getattr(self, "_legacy_layout", False):
            self.url_card.setFixedHeight(scale(40 if very_short else 50))
            self.action_card.setFixedHeight(scale(40 if very_short else 48))

        # Update root layout margins and spacing per tier
        if is_big_screen:
            body_margin = scale(18)
            root_spacing = scale(12)
        elif is_large_desktop:
            body_margin = scale(14)
            root_spacing = scale(10)
        elif is_standard_laptop:
            body_margin = scale(12)
            root_spacing = scale(8)
        else:  # compact
            body_margin = scale(8)
            root_spacing = scale(6)
        if very_short:
            body_margin = scale(8)
            root_spacing = scale(4)

        if getattr(self, "_legacy_layout", False):
            self._root_layout.setContentsMargins(body_margin, body_margin, body_margin, body_margin)
        else:
            self._root_layout.setContentsMargins(0, 0, 0, 0)

        content_column = getattr(self, "_content_column", None)
        if content_column is not None:
            if is_big_screen:
                content_column.setMaximumWidth(scale(2400))
                self._workspace_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            elif width >= 1680:
                content_column.setMaximumWidth(scale(1680))
                self._workspace_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            else:
                content_column.setMaximumWidth(16777215)
                self._workspace_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self._root_layout.setSpacing(root_spacing)

        # On laptop-width screens and below, stack the filter bar above the URL
        # entry so neither control is pushed off the right edge of the window.
        if not getattr(self, "_legacy_layout", False):
            self.sidebar_rail.show()
            self.main_workspace.show()
            self._adjust_saas_layout_for_size(width, height)
            return

    def _adjust_saas_layout_for_size(self, width: int, height: int) -> None:
        """Reflow the dashboard while keeping the compact top navigation fixed."""
        very_short = height < scale(360)

        margin = scale(24)
        top_margin = scale(18)
        self._workspace_layout.setContentsMargins(scale(18), top_margin, margin, scale(18))
        self.main_workspace.setMinimumWidth(0)

        available_width = max(0, width - 2 * margin)
        compact_topbar = width < scale(480)
        self.sidebar_brand_title.setVisible(not compact_topbar)
        self.sidebar_brand_version.setVisible(not compact_topbar)
        self.sidebar_dropzone_label.setVisible(not compact_topbar)
        self.sidebar_engine_status_dot.setVisible(not compact_topbar)
        self.sidebar_engine_status_text.setVisible(not compact_topbar)
        show_nav_labels = width >= scale(640)
        for nav_id, text_label in self.nav_text_labels.items():
            text_label.setVisible(show_nav_labels)
            button = self.nav_buttons[nav_id]
            button.setFixedSize(scale(150), scale(36))
        metric_columns = (
            4 if available_width >= scale(840) else 2 if available_width >= scale(420) else 1
        )
        self._reflow_metrics_grid(metric_columns)
        compact_metrics = available_width < scale(600)
        self.live_bandwidth_card.set_compact(compact_metrics)
        self.active_streams_card.set_compact(compact_metrics)
        self.queue_health_card.set_compact(compact_metrics)
        self.data_transferred_card.set_compact(compact_metrics)
        self._metrics_layout.invalidate()
        self.metrics_container.setMinimumHeight(self._metrics_layout.minimumSize().height())

        focused_widget = QApplication.focusWidget()
        focus_was_in_inspector = focused_widget is not None and (
            focused_widget is self.details_panel or self.details_panel.isAncestorOf(focused_widget)
        )
        focus_was_on_toggle = self.details_toggle_button.hasFocus()
        show_inspector = available_width >= scale(700)
        self._details_visible = show_inspector
        self.details_toggle_button.setVisible(not show_inspector)
        self.details_toggle_button.setToolTip(
            tr("view.show_queue") if self._narrow_details_active else tr("view.show_details")
        )
        self.details_toggle_button.setAccessibleName(self.details_toggle_button.toolTip())
        self.queue_container.setVisible(show_inspector or not self._narrow_details_active)
        self.details_panel.setVisible(show_inspector or self._narrow_details_active)
        self.queue_container.setMinimumWidth(
            scale(400)
            if show_inspector and not self._narrow_details_active
            else scale(160)
            if not self._narrow_details_active
            else 0
        )
        self.details_panel.setMinimumWidth(scale(200))
        self.details_panel.setMaximumWidth(
            16777215 if self._narrow_details_active and not show_inspector else scale(320)
        )
        if self._narrow_details_active and not show_inspector:
            self.splitter.setSizes([0, available_width])
        if not show_inspector and not self._narrow_details_active and focus_was_in_inspector:
            self.details_toggle_button.setFocus(Qt.FocusReason.OtherFocusReason)
        elif show_inspector and focus_was_on_toggle:
            self.queue_list.setFocus(Qt.FocusReason.OtherFocusReason)

        compact_header = available_width < scale(420)
        self.page_title.setVisible(False)
        if hasattr(self, "_build_page_title"):
            title_bar = self.page_title.parentWidget()
            if title_bar is not None:
                title_bar.setVisible(not show_inspector)
        if compact_header:
            self.start_button.setText("")
            self.start_button.setMinimumWidth(scale(44))
            self.start_button.setMaximumWidth(scale(44))
            self.start_button.setVisible(True)
        else:
            self.start_button.setText("")
            self.start_button.setMinimumWidth(0)
            self.start_button.setMaximumWidth(0)
            self.start_button.setVisible(False)
        self.start_button.setToolTip(tr("button.start_all"))

        compact_url_action = available_width < scale(420)
        self.add_button.setText("" if compact_url_action else tr("button.new_download"))
        self.add_button.setFixedHeight(scale(36))
        self.add_button.setToolTip(tr("button.queue_url"))
        self.add_button.setAccessibleName(tr("button.queue_url"))
        self.add_button.setIcon(qta.icon("fa5s.plus", color="#FFFFFF"))
        self.add_button.setProperty("iconic", None)
        self.add_button.setMinimumWidth(scale(44 if compact_url_action else 148))
        self.add_button.setMaximumWidth(scale(44) if compact_url_action else 16777215)
        self.add_button.style().unpolish(self.add_button)
        self.add_button.style().polish(self.add_button)

        header_width = max(0, available_width - scale(32))
        tabs_width = self.filter_tabs.sizeHint().width()
        compact_filters = available_width < scale(620)
        self.filter_tabs.setVisible(not compact_filters)
        self.filter_tabs.setUsesScrollButtons(compact_filters)
        self.compact_filter_combo.setVisible(compact_filters)
        filter_width = (
            self.compact_filter_combo.sizeHint().width() if compact_filters else tabs_width
        )
        search_width = max(scale(80), min(scale(195), header_width - filter_width - scale(8)))
        self.search_field.setFixedWidth(search_width)
        self.search_field.setVisible(True)
        self.url_label.setVisible(available_width >= scale(700))
        url_layout = self.unified_url_card.layout()
        if url_layout is not None:
            url_layout.setContentsMargins(scale(14), scale(10), scale(14), scale(10))
            url_layout.setSpacing(scale(12))
        self.sidebar_dropzone_toggle.setAccessibleName(tr("sidebar.floating_drop_zone"))
        self.start_button.setFixedHeight(scale(38))
        if very_short:
            self.setMinimumSize(scale(BP_MIN_WIDTH), scale(BP_MIN_HEIGHT))

    def _reflow_metrics_grid(self, columns: int) -> None:
        """Place metric cards in the reference layout or a compact variant."""
        if columns == self._metrics_columns:
            return
        for card in self._metrics_cards:
            self._metrics_layout.removeWidget(card)

        placements: tuple[tuple[QWidget, int, int, int, int], ...]
        if columns == 4:
            placements = (
                (self.live_bandwidth_card, 0, 0, 2, 1),
                (self.active_streams_card, 0, 1, 1, 1),
                (self.queue_health_card, 1, 1, 1, 1),
                (self.data_transferred_card, 0, 2, 2, 2),
            )
        elif columns == 2:
            placements = (
                (self.live_bandwidth_card, 0, 0, 2, 2),
                (self.active_streams_card, 0, 2, 1, 2),
                (self.queue_health_card, 1, 2, 1, 2),
                (self.data_transferred_card, 2, 0, 1, 4),
            )
        else:
            placements = tuple((card, row, 0, 1, 4) for row, card in enumerate(self._metrics_cards))

        for item, row, column, row_span, column_span in placements:
            self._metrics_layout.addWidget(item, row, column, row_span, column_span)
        self._metrics_columns = columns

    def _toggle_narrow_details(self) -> None:
        """Switch between the queue and details in a narrow workspace."""
        if self._details_visible:
            return
        self._narrow_details_active = not self._narrow_details_active
        showing = self._narrow_details_active
        tip = tr("view.show_queue") if showing else tr("view.show_details")
        self.details_toggle_button.setToolTip(tip)
        self.details_toggle_button.setAccessibleName(tip)
        self._view_details_action.setText(tip)
        self._view_details_action.setToolTip(tip)
        self._animate_details_panel(showing)
        self._adjust_layout_for_size(self.width(), self.height())

    def _animate_details_panel(self, show: bool) -> None:
        """Slide the details panel in and out with a smooth transition."""
        panel = self.details_panel
        if self._details_animation is not None:
            self._details_animation.stop()
        animation = QPropertyAnimation(panel, b"maximumWidth", self)
        self._details_animation = animation
        animation.setDuration(220)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        if show:
            panel.setVisible(True)
            animation.setStartValue(0)
            animation.setEndValue(scale(280))
        else:
            animation.setStartValue(max(panel.width(), scale(40)))
            animation.setEndValue(0)
        animation.start()

    def _adjust_metrics_columns(self, width: int) -> None:
        """Metrics are locked to a single horizontal row; nothing wraps or hides."""
        return

    def _adjust_toolbar_for_width(self, width: int) -> None:
        """Hide secondary queue controls when the available width gets tight."""
        self.category_combo.setVisible(width >= BP_CATEGORY_FILTER)
        show_filter = width >= BP_FILTER
        self.filter_tabs.setVisible(show_filter)
        self.search_field.setMinimumWidth(scale(120) if show_filter else max(scale(80), width // 3))

    def _on_search_changed(self, text: str) -> None:
        self._search_text = text.strip()
        self._search_debounce.start(180)

    def _apply_queue_filters(self, *_args: object) -> None:
        """Re-read the filter/sort controls and rebuild the visible rows."""
        self._status_filter = str(
            self.filter_tabs.tabData(self.filter_tabs.currentIndex()) or FILTER_ALL
        )
        self._category_filter = str(self.category_combo.currentData() or "")
        self._sort_key = str(self.sort_combo.currentData() or SORT_PRIORITY)
        self._sort_descending = self._sort_key != SORT_PRIORITY
        self._render_queue()

    def _visible_items(self) -> list[DownloadStatus]:
        """Return the ordered list of queue items visible in the current view.

        Applies the status filter and the search text before applying the chosen
        sort, so a filtered view is a stable list the row widgets map onto by
        index.
        """
        items = [
            item for item in self.queue.ordered_items() if matches_filter(item, self._status_filter)
        ]
        if self._category_filter:
            items = [item for item in items if item.category == self._category_filter]
        if self._search_text:
            needle = self._search_text.lower()
            items = [item for item in items if needle in item.url.lower()]
        return sort_items(items, self._sort_key, self._sort_descending)

    def _update_metrics(self) -> None:
        active = sum(item.is_running for item in self.queue.items)
        complete = sum(item.is_complete for item in self.queue.items)
        failed = sum(bool(item.error) for item in self.queue.items)
        throughput = sum(max(0.0, item.speed) for item in self.queue.items if item.is_running)
        today_bytes, _all_time_bytes = self._usage_store.totals()

        self._live_throughput = throughput
        self.live_bandwidth_card.update_speed(throughput * 8 / 1_000_000, throughput / 1_000_000)
        self.live_bandwidth_card.set_engine_ready(True)
        active_threads = sum(
            max(1, thread_count) if isinstance(thread_count, int) else 1
            for item in self.queue.items
            if item.is_running
            for thread_count in (item.metadata.get("active_threads", 1),)
        )
        self.active_streams_card.update_streams(active, active_threads)
        self.queue_health_card.update_health(complete, active)
        self.data_transferred_card.update_transferred(
            today_bytes / 1_000_000_000,
            _all_time_bytes / 1_000_000_000,
        )

        # Update status label in top header
        if active > 0:
            self.status_label.setText(tr("status.processing"))
            self.status_label.setProperty("state", "processing")
        else:
            self.status_label.setText(tr("status.ready"))
            self.status_label.setProperty("state", "ready")
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

        # Update status bar
        total = len(self.queue.items)
        if time.monotonic() >= self._toast_until:
            self.status_bar.clearMessage()
            self.total_items_label.setText(
                f"{total} download{'s' if total != 1 else ''} • {active} active • {failed} failed"
            )

        # Update usage label
        self.usage_label.setText(
            f"Today {format_bytes(today_bytes)} · Total {format_bytes(_all_time_bytes)}"
        )

        telemetry_labels = getattr(self, "telemetry_labels", None)
        if telemetry_labels is not None:
            telemetry_labels["speed"].setText(format_speed_full(throughput))
            telemetry_labels["active"].setText(str(active))

    def _show_toast(self, message: str, duration_ms: int = 3200) -> None:
        """Show transient status feedback without the metrics timer replacing it."""
        self._toast_until = time.monotonic() + duration_ms / 1000
        self.status_bar.showMessage(message, duration_ms)

    def _sync_display_scale(self) -> None:
        """Re-scale when this window is on a screen with a different pixel density.

        The scale factor is captured once at launch, which is wrong on the two
        setups users hit most: a laptop with an external monitor at a different
        scale, and a display whose scale is changed in Windows settings while
        Aurelia is open. Every breakpoint, padding and fixed height is measured
        against this factor, so a stale value does not merely look wrong, it
        drops controls that no longer fit.
        """
        screen = self.screen()
        factor = scale_factor_for(screen.logicalDotsPerInch())
        if abs(factor - scale_factor()) < SCALE_EPSILON:
            return
        self._apply_scale_factor(factor)

    def _apply_scale_factor(self, factor: float) -> None:
        """Adopt *factor* and rebuild everything that was measured with the old one."""
        set_scale_factor(factor)
        self.setStyleSheet(build_stylesheet())
        self._refresh_telemetry_icons()

        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            geometry = screen.availableGeometry()
            # The minimum has to be clamped to the screen: a scaled minimum that
            # is larger than the display leaves a window the user cannot fit.
            self.setMinimumSize(
                min(BP_MIN_WIDTH, geometry.width()),
                min(BP_MIN_HEIGHT, geometry.height()),
            )

        self._adjust_layout_for_size(self.width(), self.height())
        # Rows size themselves at construction, so they are the one thing a
        # re-layout of the existing widgets cannot fix.
        self._render_queue()
        logger.info("Display scale changed to %.2fx", scale_factor())

    def _show_download_popup(self, status: DownloadStatus) -> None:
        """Track *status* in the compact panel and put it on screen.

        Reused for the next download rather than a new panel each time: a stack
        of panels is the opposite of compact, and the controls mean the same
        thing for every item.
        """
        popup = self._download_popup
        if popup is None:
            popup = DownloadDialog(self)
            popup.start_requested.connect(self._start_popup_item)
            popup.pause_requested.connect(self._pause_popup_item)
            popup.resume_requested.connect(self._resume_popup_item)
            popup.cancel_requested.connect(self._cancel_popup_item)
            popup.open_file_requested.connect(self._open_popup_file)
            popup.open_folder_requested.connect(self._open_popup_folder)
            popup.completion_action_changed.connect(self._set_completion_action_from_popup)
            popup.dismissed.connect(self._on_download_popup_dismissed)
            self._download_popup = popup

        popup.track(status)
        popup_index = popup.completion_action_combo.findData(self._completion_action)
        popup.completion_action_combo.setCurrentIndex(max(0, popup_index))
        popup.show()
        _safe_raise(popup)

    def _on_download_popup_dismissed(self) -> None:
        """Closing the progress panel never raises or quits the main window."""
        popup = self._download_popup
        if popup is None:
            return
        status = popup.tracked_item()
        if status is not None and status.is_complete:
            status_id = id(status)
            if status_id not in self._notified_complete:
                self._notified_complete.add(status_id)
                self._tray_manager.show_notification(
                    tr("completion_popup.title"),
                    tr("notification.download_finished", filename=_filename_for(status)),
                    "info",
                    duration_ms=4000,
                )

    def _toggle_drop_zone(self) -> None:
        visible = self._drop_zone is not None and self._drop_zone.isVisible()
        if visible:
            self._hide_drop_zone()
        else:
            self._show_drop_zone()

    def _show_drop_zone(self) -> None:
        if self._drop_zone is None:
            self._drop_zone = FloatingDropZone(self)
            self._drop_zone.url_dropped.connect(self._on_drop_zone_url)
            self._drop_zone.position_changed.connect(self._save_drop_zone_position)
        x = int(cast(int, self.database.get_setting("drop_zone_x", -1)))
        y = int(cast(int, self.database.get_setting("drop_zone_y", -1)))
        if x >= 0 and y >= 0:
            self._drop_zone.move(x, y)
        else:
            screen = QApplication.primaryScreen()
            if screen is not None:
                geometry = screen.availableGeometry()
                self._drop_zone.move(
                    geometry.right() - self._drop_zone.width() - scale(24),
                    geometry.bottom() - self._drop_zone.height() - scale(24),
                )
        self._drop_zone.apply_theme(current_theme())
        self._drop_zone.show()
        _safe_raise(self._drop_zone)
        self.database.set_setting("drop_zone_visible", True)
        if hasattr(self, "drop_zone_button"):
            self.drop_zone_button.setChecked(True)
        if hasattr(self, "_drop_zone_action"):
            self._drop_zone_action.setChecked(True)
        self._tray_manager.set_drop_zone_visible(True)

    def _hide_drop_zone(self) -> None:
        if self._drop_zone is not None:
            position = self._drop_zone.pos()
            self._save_drop_zone_position(position.x(), position.y())
            self._drop_zone.hide()
        self.database.set_setting("drop_zone_visible", False)
        if hasattr(self, "drop_zone_button"):
            self.drop_zone_button.setChecked(False)
        if hasattr(self, "_drop_zone_action"):
            self._drop_zone_action.setChecked(False)
        self._tray_manager.set_drop_zone_visible(False)

    def _save_drop_zone_position(self, x: int, y: int) -> None:
        self.database.set_setting("drop_zone_x", int(x))
        self.database.set_setting("drop_zone_y", int(y))

    def _on_drop_zone_url(self, url: str) -> None:
        try:
            self._probe_then_confirm(url, 0.0)
        except Exception as exc:
            logger.warning("Could not open dropped URL: %s", exc)
            self.status_label.setText(str(exc))

    def _check_interrupted_downloads(self) -> None:
        interrupted = self.database.get_interrupted_downloads()
        if not interrupted:
            return

        banner: Any = getattr(self, "_interrupted_banner", None)
        if banner is None:
            new_banner: Any = QFrame()
            new_banner.setObjectName("interruptedDownloadBanner")
            layout = QHBoxLayout(new_banner)
            layout.setContentsMargins(scale(12), scale(8), scale(12), scale(8))
            label = QLabel()
            label.setWordWrap(True)
            resume_button = QPushButton(tr("interrupted.resume_all"))
            dismiss_button = QPushButton(tr("interrupted.dismiss"))
            resume_button.clicked.connect(self._resume_interrupted_downloads)
            dismiss_button.clicked.connect(self._dismiss_interrupted_downloads)
            layout.addWidget(label, 1)
            layout.addWidget(resume_button)
            layout.addWidget(dismiss_button)
            new_banner._label = label
            new_banner._resume_button = resume_button
            new_banner._dismiss_button = dismiss_button
            self._interrupted_banner = new_banner
            self._root_layout.insertWidget(1, new_banner)
            banner = new_banner

        banner._label.setText(tr("interrupted.message", count=len(interrupted)))
        banner.show()
        banner.setVisible(True)

    def _show_interrupted_download_prompt(self) -> None:
        self._check_interrupted_downloads()

    def _resume_interrupted_downloads(self) -> None:
        interrupted = self.database.get_interrupted_downloads()
        for record in interrupted:
            url = str(record.get("url") or "")
            if not url:
                continue
            for status in self.queue.items:
                if status.url == url:
                    status.is_paused = False
                    status.error = ""
                    status.resume_offset = max(status.resume_offset, status.downloaded)
        for record in interrupted:
            url = str(record.get("url") or "")
            filename = str(record.get("filename") or "")
            file_path = str(record.get("file_path") or "")
            file_size = int(cast(int | None, record.get("file_size")) or 0)
            if url:
                self.database.record_download(url, filename, file_path, file_size, "active")
        if hasattr(self, "_interrupted_banner"):
            self._interrupted_banner.hide()
        self.start_queue(include_scheduled=False)

    def _dismiss_interrupted_downloads(self) -> None:
        interrupted_urls = {
            str(record.get("url") or "") for record in self.database.get_incomplete_downloads()
        }
        self.database.mark_interrupted_paused()
        for status in self.queue.items:
            if status.url in interrupted_urls:
                status.is_running = False
                status.is_paused = True
                status.error = ""
        self.queue.save_to_file(self.queue.storage_path)
        self._render_queue()
        if hasattr(self, "_interrupted_banner"):
            self._interrupted_banner.hide()

    def _popup_item(self) -> DownloadStatus | None:
        popup = self._download_popup
        if popup is None or not popup.isVisible():
            return None
        return popup.tracked_item()

    def _start_popup_item(self) -> None:
        """Start the tracked item alone, without touching the rest of the queue."""
        status = self._popup_item()
        popup = self._download_popup
        if status is None or popup is None:
            return
        if status.error:
            # The panel offers Retry on a failure. Re-arming is the queue's job so
            # the retry budget stays counted in one place.
            if not self.queue.retry_item(status):
                popup.show_message(tr("popup.no_retries_left"))
                return
            self._render_queue()
        waiting_for_slot = (
            self._runner_thread is not None
            and self._runner_thread.is_alive()
            and sum(item.is_running for item in self.queue.items)
            >= max(1, int(getattr(self.manager, "max_concurrent_downloads", 16)))
        )
        self._drain_one(status)
        if waiting_for_slot:
            popup.show_message(tr("popup.busy"))
        popup.refresh()

    def _drain_one(self, status: DownloadStatus) -> None:
        """Run one explicit Start request without starting unrelated queued items."""
        self.queue.resume_item(status)
        self._forced_ready_status_ids.add(id(status))
        if self._runner_thread is not None and self._runner_thread.is_alive():
            return
        forced_status_id = id(status)
        self._runner_thread = threading.Thread(
            target=self._run_queue,
            args=(True, forced_status_id),
            daemon=True,
        )
        self._runner_thread.start()

    def _pause_popup_item(self) -> None:
        status = self._popup_item()
        if status is None:
            return
        self.queue.pause_item(status)
        self._render_queue()
        if self._download_popup is not None:
            self._download_popup.refresh()

    def _resume_popup_item(self) -> None:
        status = self._popup_item()
        if status is None:
            return
        self.queue.resume_item(status)
        self._render_queue()
        if self._download_popup is not None:
            self._download_popup.refresh()

    def _cancel_popup_item(self) -> None:
        """Cancel stops the transfer but keeps the item, so it can be retried."""
        status = self._popup_item()
        if status is None:
            return
        cancel = status.ensure_cancel_event()
        if cancel is not None:
            cancel.set()
        # The panel reflects the request immediately: the worker thread is the
        # one that actually stops, and it may take a moment. Leaving is_running
        # true until then shows a download the user just asked to cancel.
        status.is_running = False
        if self._download_popup is not None:
            self._download_popup.refresh()

    def _open_popup_file(self) -> None:
        """Open the finished file the panel is tracking."""
        status = self._popup_item()
        if status is None or not status.destination:
            return
        path = Path(status.destination)
        if not path.exists():
            self.status_label.setText(tr("status.file_missing", path=path.name))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _open_popup_folder(self) -> None:
        """Open the folder holding the finished file the panel is tracking."""
        status = self._popup_item()
        if status is None or not status.destination:
            return
        target = Path(status.destination).parent
        if not target.is_dir():
            self.status_label.setText(tr("status.folder_missing", path=target.name))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _refresh_usage_counter(self) -> None:
        today, all_time = self._usage_store.totals()
        self.usage_label.setText(
            tr("usage.counter", today=format_bytes(today), total=format_bytes(all_time))
        )

    def open_scheduler_dialog(self) -> None:
        dialog = SchedulerDialog(
            self._scheduler_start,
            self._scheduler_stop,
            self._scheduler_enabled,
            self._completion_action,
            parent=self,
        )
        if dialog.exec() == dialog.DialogCode.Accepted:
            (
                enabled,
                start_time,
                stop_time,
                action,
                _schedule_type,
                _schedule_days,
                _schedule_day,
            ) = dialog.values()
            self._scheduler_enabled = enabled
            self._scheduler_start = start_time
            self._scheduler_stop = stop_time
            self._completion_action = action
            self.completion_action_combo.setCurrentIndex(
                self.completion_action_combo.findData(action)
            )
            self.config_manager.set("scheduler.enabled", enabled)
            self.config_manager.set("scheduler.start_time", start_time)
            self.config_manager.set("scheduler.stop_time", stop_time)
            self.config_manager.set("features.completion_action", action)
            self.config_manager.save()

    def _set_completion_action(self, _index: int) -> None:
        action = str(self.completion_action_combo.currentData() or "none")
        self._completion_action = action
        self.config_manager.set("features.completion_action", action)
        self.config_manager.save()
        if self._download_popup is not None:
            index = self._download_popup.completion_action_combo.findData(action)
            self._download_popup.completion_action_combo.setCurrentIndex(max(0, index))

    def _set_completion_action_from_popup(self, action: str) -> None:
        self._completion_action = action
        index = self.completion_action_combo.findData(action)
        self.completion_action_combo.setCurrentIndex(max(0, index))
        self.config_manager.set("features.completion_action", action)
        self.config_manager.save()

    def _check_scheduler_window(self) -> None:
        if not self._scheduler_enabled:
            return
        now = time.localtime()
        current = now.tm_hour * 60 + now.tm_min
        start_hour, start_minute = (int(part) for part in self._scheduler_start.split(":"))
        stop_hour, stop_minute = (int(part) for part in self._scheduler_stop.split(":"))
        start = start_hour * 60 + start_minute
        stop = stop_hour * 60 + stop_minute
        inside = current >= start if start <= stop else current >= start or current < stop
        if inside:
            if not self._scheduler_inside_window:
                self._scheduler_inside_window = True
                self.resume_queue()
                if self.queue.items:
                    self.start_queue(include_scheduled=True)
        else:
            if self._scheduler_inside_window:
                self._scheduler_inside_window = False
            if any(item.is_running for item in self.queue.items):
                self.pause_queue()

    def _check_completion_action(self) -> None:
        active = any(item.is_running for item in self.queue.items)
        queued = any(
            not item.is_complete and not item.is_running and not item.is_paused
            for item in self.queue.items
        )
        if active or queued:
            self._completion_was_active = True
            return
        if not self._completion_was_active:
            return
        self._completion_was_active = False
        action = self._completion_action
        if action == "none":
            return
        if action == "exit":
            self.quit_application()
            return
        if action in {"sleep", "shutdown"}:
            dialog = ShutdownCountdownDialog(action, self)
            dialog.exec()

    def _refresh_download_address(self, status: DownloadStatus) -> None:
        refreshed, accepted = QInputDialog.getText(
            self,
            tr("context.refresh_address"),
            tr("refresh.address_prompt"),
            text=status.url,
        )
        if not accepted:
            return
        refreshed = refreshed.strip()
        if not refreshed:
            return
        try:
            refreshed = validate_url(refreshed)
        except ValueError as exc:
            self.status_label.setText(str(exc))
            return
        partial_target = self._partial_download_target(status)
        if partial_target is not None:
            status.destination = partial_target
        status.url = refreshed
        status.error = ""
        status.is_paused = True
        status.is_running = False
        status.cancel_event = None
        self.queue.save_to_file(self.queue.storage_path)
        self.status_label.setText(tr("refresh.address_updated"))
        self._render_queue()

    def _partial_download_target(self, status: DownloadStatus) -> str | None:
        destination = Path(status.destination or self.manager.output_dir)
        if not destination.is_dir():
            return None

        if destination.resolve() == Path(self.manager.output_dir).resolve():
            category_root = destination
            if category_root.name != "Aurelia Download Manager":
                category_root /= "Aurelia Download Manager"
            destination = category_root / category_for_url(status.url)

        filename = filename_from_url(status.url)
        base = destination / filename
        for index in range(1000):
            candidate = (
                base if index == 0 else base.with_name(f"{base.stem} ({index}){base.suffix}")
            )
            if candidate.exists() or Path(f"{candidate}.resume.json").exists():
                return str(candidate)
            if destination.is_dir() and any(
                child.suffix == candidate.suffix and child.name.startswith(f"{candidate.stem}.part")
                for child in destination.iterdir()
            ):
                return str(candidate)
        return None

    @staticmethod
    def _is_pure_playlist_url(url: str) -> bool:
        """True only for a dedicated playlist, not a watch link with ``&list=``.

        A single video that happens to carry a playlist parameter must probe as
        one song (``noplaylist``), so it is *not* treated as a pure playlist.
        """
        lower = url.lower()
        if "list=" not in lower and "/playlist" not in lower:
            return False
        if "v=" in lower or "/watch" in lower or "youtu.be/" in lower:
            return False
        return True

    def _open_playlist_selection(
        self,
        url: str,
        scheduled_at: float,
        entries: list[dict[str, object]] | None = None,
    ) -> None:
        self._probe_coordinator.open_playlist_selection(
            url, scheduled_at, entries, playlist_dialog_cls=PlaylistDialog
        )

    def _notify_completions_in_background(self) -> None:
        """Notify through the tray when a queue item newly completes."""
        current_ids = {id(item) for item in self.queue.items}
        self._notified_complete &= current_ids

        for item in self.queue.items:
            if not item.is_complete:
                continue
            if id(item) in self._notified_complete:
                continue
            self._notified_complete.add(id(item))
            self._completion_sound.play()
            self._tray_manager.show_notification(
                tr("completion_popup.title"),
                tr("notification.download_finished", filename=_filename_for(item)),
                "info",
                duration_ms=4000,
            )
            break

    def _refresh_running_queue(self) -> None:
        self._sync_display_scale()
        self._refresh_usage_counter()
        self._check_scheduler_window()
        # Claiming browser captures has to happen on the timer rather than on a
        # callback: the bridge runs in another process and reaches the window
        # through the inbox, so this tick is the only place that can pick them up.
        self._collect_browser_captures()
        if self._runner_thread is not None and not self._runner_thread.is_alive():
            self._runner_thread = None
            self.status_label.setText(tr("status.ready"))
        if self._runner_thread is None and self.queue.auto_start_items():
            self._start_auto_items()
        for item in self._visible_items():
            row = self._row_widgets.get(id(item))
            if row is not None:
                row.update_from_status()
        self._update_metrics()
        selected = self.queue_list.currentRow()
        visible = self._visible_items()
        if 0 <= selected < len(visible):
            self._selected_status = visible[selected]
            self.details_panel.set_status(visible[selected])
        else:
            self._selected_status = None
        # Re-evaluated every tick, not just on selection: a download that was
        # still running when the row was selected has no file yet, so the
        # button would stay disabled forever once the bytes landed.
        self._refresh_convert_button(visible[selected] if 0 <= selected < len(visible) else None)
        popup = self._download_popup
        if popup is not None and popup.isVisible():
            popup.refresh()
        self._notify_completions_in_background()
        if self._runner_thread is None and self.queue.due_scheduled_items():
            self.start_queue()
        self._check_completion_action()

    def _collect_browser_captures(self) -> None:
        """Take over any capture the browser handed over, and show the panel."""
        self._bridge_coordinator.collect_browser_captures(
            touch_heartbeat_fn=touch_heartbeat,
            drain_captures_fn=cast(Callable[[], list[object]], drain_captures),
        )

    def _on_queue_selected(self) -> None:
        row = self.queue_list.currentRow()
        visible = self._visible_items()
        if 0 <= row < len(visible):
            self._selected_status = visible[row]
            self.details_panel.set_status(visible[row])
        else:
            self.details_panel.set_status(None)
        self._refresh_convert_button(visible[row] if 0 <= row < len(visible) else None)

    def _toggle_selected_pause(self) -> None:
        """Pause or resume the download currently shown in the inspector."""
        status = self._selected_item()
        if status is None:
            return
        if status.is_paused:
            self.queue.resume_item(status)
            self.status_label.setText(tr("status.queue_resumed"))
        else:
            self.queue.pause_item(status)
            self.status_label.setText(tr("status.queue_paused"))
        self._render_queue()

    def _convertible_source(self, status: DownloadStatus | None) -> Path | None:
        """The file a conversion could run on, or None.

        Conversion needs bytes that are actually on disk, so a still-running or
        still-queued download has nothing to convert.
        """
        if status is None or not status.destination:
            return None
        path = Path(status.destination)
        return path if path.is_file() else None

    def _refresh_convert_button(self, status: DownloadStatus | None) -> None:
        self.convert_button.setEnabled(self._convertible_source(status) is not None)

    def open_convert_dialog(self) -> None:
        """Open the conversion dialog for the selected download."""
        source = self._convertible_source(self._selected_item())
        if source is None:
            self.status_label.setText(tr("details.convert_hint_not_ready"))
            return
        dialog = ConvertDialog(source, self)
        dialog.conversion_succeeded.connect(lambda _path: self._completion_sound.play())
        dialog.exec()

    def _render_queue(self) -> None:
        self.queue_list.clear()
        self._row_widgets = {}
        visible = self._visible_items()
        total_items = len(self.queue.items)
        active_items = sum(item.is_running for item in self.queue.items)
        failed_items = sum(bool(item.error) for item in self.queue.items)
        self.total_items_label.setText(
            f"{total_items} download{'s' if total_items != 1 else ''} • "
            f"{active_items} active • {failed_items} failed"
        )
        for item in visible:
            row = DownloadRow(
                item,
                on_pause=lambda _checked=False, s=item: self._pause_single(s),
                on_resume=lambda _checked=False, s=item: self._resume_single(s),
                on_remove=lambda _checked=False, s=item: self._remove_single(s),
            )
            row.update_from_status()
            row_item = QListWidgetItem()
            row_item.setSizeHint(row.sizeHint())
            self.queue_list.addItem(row_item)
            self.queue_list.setItemWidget(row_item, row)
            self._row_widgets[id(item)] = row

        self._update_empty_state(visible)
        if visible:
            self.queue_stack.setCurrentWidget(self.queue_list)
            self.queue_list.setCurrentRow(0)
            self._selected_status = visible[0]
            self.details_panel.set_status(visible[0])
        else:
            self._selected_status = None
            self.queue_stack.setCurrentWidget(self.queue_empty_widget)
            self.details_panel.set_status(None)
        self._update_metrics()

    def _update_empty_state(self, visible: list[DownloadStatus]) -> None:
        """Show a distinct message when the queue is empty vs merely filtered out."""
        self.queue_empty_hint.setVisible(not self.queue.items)
        if visible:
            self.queue_empty_label.setText(tr("queue.empty"))
        elif self.queue.items and (
            self._search_text or self._status_filter != FILTER_ALL or self._category_filter
        ):
            self.queue_empty_label.setText(tr("queue.no_matches"))
            self.queue_empty_action.setText(tr("queue.clear_filters"))
            self.queue_empty_action.setIcon(QIcon(icon_path("close")))
        else:
            self.queue_empty_label.setText(tr("queue.empty"))
            self.queue_empty_action.setText(tr("button.queue_url"))
            self.queue_empty_action.setIcon(QIcon(icon_path("download")))

    def _handle_empty_state_action(self) -> None:
        """Guide the user from an empty queue or restore a filtered queue."""
        if self.queue.items and (
            self._search_text or self._status_filter != FILTER_ALL or self._category_filter
        ):
            self.search_field.clear()
            all_tab = next(
                index
                for index in range(self.filter_tabs.count())
                if self.filter_tabs.tabData(index) == FILTER_ALL
            )
            self.filter_tabs.setCurrentIndex(all_tab)
            self.category_combo.setCurrentIndex(self.category_combo.findData(""))
            self._apply_queue_filters()
            return
        self._focus_url_field()

    def _pause_single(self, status: DownloadStatus) -> None:
        self.queue.pause_item(status)
        self._render_queue()

    def _resume_single(self, status: DownloadStatus) -> None:
        self._drain_one(status)
        self._render_queue()

    def _remove_single(self, status: DownloadStatus) -> None:
        self.queue.remove_status(status)
        self.status_label.setText(tr("status.item_removed"))
        self._render_queue()

    def _toggle_schedule_time(self, enabled: bool) -> None:
        if enabled:
            earliest = QDateTime.currentDateTime().addSecs(60)
            self.schedule_time_input.setMinimumDateTime(earliest)
            if self.schedule_time_input.dateTime().toSecsSinceEpoch() < earliest.toSecsSinceEpoch():
                self.schedule_time_input.setDateTime(earliest.addSecs(240))
        self.schedule_time_input.setVisible(enabled)

    def _set_clipboard_monitor(self, enabled: bool) -> None:
        self._clipboard_monitor_enabled = bool(enabled)
        self.settings.setValue("downloads/monitor_clipboard", self._clipboard_monitor_enabled)
        browser_widget = getattr(self, "browser_widget", None)
        if browser_widget is not None and hasattr(browser_widget, "set_clipboard_monitor_checked"):
            browser_widget.set_clipboard_monitor_checked(self._clipboard_monitor_enabled)

    def _set_auto_capture_enabled(self, enabled: bool) -> None:
        self._capture_registry.set_capture_enabled(bool(enabled))
        browser_widget = getattr(self, "browser_widget", None)
        if browser_widget is not None and hasattr(browser_widget, "set_auto_capture_checked"):
            browser_widget.set_auto_capture_checked(self._capture_registry.get_capture_state()[0])

    def _on_clipboard_changed(self) -> None:
        self._bridge_coordinator.on_clipboard_changed()

    def _scheduled_start_time(self) -> float:
        if (
            hasattr(self, "schedule_checkbox")
            and self.schedule_checkbox.isChecked()
            and hasattr(self, "schedule_time_input")
        ):
            return float(self.schedule_time_input.dateTime().toSecsSinceEpoch())
        if not self._scheduler_enabled:
            return 0.0
        if not hasattr(self, "schedule_time_input"):
            return 0.0
        return float(self.schedule_time_input.dateTime().toSecsSinceEpoch())

    def add_url_to_queue(self) -> None:
        candidate = self.url_field.text().strip()
        if not candidate:
            self.status_label.setText(tr("status.enter_url"))
            return
        lines = [line.strip() for line in candidate.splitlines() if line.strip()]
        if len(lines) > 1:
            entries: list[dict[str, object]] = []
            for line in lines:
                try:
                    entries.append(
                        {"webpage_url": validate_url(line), "title": filename_from_url(line)}
                    )
                except ValueError as exc:
                    self.status_label.setText(str(exc))
                    return
            self._open_playlist_selection(
                str(entries[0].get("webpage_url", "") if entries else ""),
                self._scheduled_start_time(),
                entries,
            )
            return
        try:
            candidate = validate_url(candidate)
        except ValueError as exc:
            self.status_label.setText(str(exc))
            return
        is_playlist_url = self._is_pure_playlist_url(candidate)
        if is_playlist_url:
            self._open_playlist_selection(candidate, self._scheduled_start_time())
            return
        is_media_url = DownloadManager._is_youtube_url(candidate)
        scheduled_at = self._scheduled_start_time()

        # Media links get a quality choice before any bytes are fetched, so the
        # user never ends up with a 3 GB HEVC rendition they cannot play.
        if is_media_url:
            self._probe_then_queue(candidate, scheduled_at)
            return

        self._probe_then_confirm(candidate, scheduled_at)

    def _queue_url(
        self,
        url: str,
        scheduled_at: float,
        media_format: str,
        convert_profile: str = "",
        convert_quality: str = "",
        *,
        destination: str = "",
        category: str = "",
        auto_start: bool | None = None,
        metadata: dict[str, object] | None = None,
        duplicate_checked: bool = False,
        allow_duplicate: bool = False,
    ) -> None:
        """Add *url* to the queue with its rendition and output target pinned.

        ``convert_profile`` turns the conversion into part of the job: it runs
        automatically once the bytes land, so the user never has to come back
        and start a second step.
        """
        try:
            url = validate_url(url)
        except ValueError as exc:
            self.status_label.setText(str(exc))
            return

        if convert_profile == "mp3":
            category = "Music"
        elif not category:
            category = category_for_url(url)
        if category == "Music" and not convert_profile:
            convert_profile = "mp3"
            convert_quality = convert_quality or "192k"

        filename = str(
            (metadata or {}).get("filename")
            or (Path(destination).name if destination else filename_from_url(url))
        )
        if convert_profile == "mp3" and Path(filename).suffix.lower() != ".mp3":
            filename = f"{Path(filename).stem}.mp3"
        candidate_size = (metadata or {}).get("size", 0)
        file_size = int(candidate_size) if isinstance(candidate_size, int | float) else 0
        if duplicate_checked:
            proceed, resolved_destination = True, destination
        else:
            proceed, resolved_destination, allow_duplicate = self._duplicate_preflight(
                url,
                filename,
                file_size,
                category,
                destination=destination,
            )
        if not proceed:
            return
        destination = resolved_destination or destination
        if allow_duplicate and metadata is not None:
            metadata = {**metadata, "filename": Path(destination).name}

        if (
            self.queue.duplicate_detection
            and not allow_duplicate
            and self.queue.has_url(
                url,
                media_format=media_format,
                convert_profile=convert_profile,
                convert_quality=convert_quality,
            )
        ):
            self.status_label.setText(tr("status.duplicate_skipped"))
            return
        if destination and Path(destination).exists():
            self.status_label.setText(tr("confirmation.file_exists"))
            return
        if (
            not destination
            and self.queue.duplicate_detection
            and self.queue.has_existing_file(url, self.manager.output_dir)
        ):
            self.status_label.setText(tr("status.duplicate_skipped"))
            return
        try:
            status = self.queue.add_url(
                url,
                scheduled_at=scheduled_at,
                media_format=media_format,
                convert_profile=convert_profile,
                convert_quality=convert_quality,
                auto_start=(self._auto_start_downloads() if auto_start is None else auto_start),
                destination=destination,
                category=category,
                metadata=metadata,
                allow_duplicate=allow_duplicate,
            )
        except ValueError as exc:
            self.status_label.setText(str(exc))
            return
        if metadata:
            size = metadata.get("size")
            if isinstance(size, (int, float)) and size > 0:
                status.total_size = int(size)
            status.metadata.update(metadata)
            self.queue.save_to_file(self.queue.storage_path)
        self.status_label.setText(
            tr("status.download_scheduled")
            if scheduled_at > time.time()
            else tr("status.url_queued")
        )
        self.url_field.setText("")
        self._render_queue()
        # The rendition has just been chosen, which is the moment the user is
        # actually watching. The panel is where they start, watch, or pause it
        # without going back to the queue.
        self._show_download_popup(status)
        self._start_auto_items()

    def _duplicate_preflight(
        self,
        url: str,
        filename: str,
        file_size: int,
        category: str,
        *,
        destination: str = "",
    ) -> tuple[bool, str, bool]:
        if not self._warn_duplicates:
            return True, destination, False
        result: DuplicateResult = check_duplicate(
            url,
            filename=filename,
            file_size=file_size,
            output_dir=self.manager.output_dir,
            database=self.database,
            category=category,
            destination=destination or None,
        )
        if not result.is_duplicate:
            return True, destination, False

        dialog = DuplicateWarningDialog(
            filename,
            result.file_size or file_size,
            result.existing_file_path,
            result.downloaded_date,
            self,
        )
        if dialog.exec() != dialog.DialogCode.Accepted or dialog.action != "rename":
            return False, destination, False

        target = category_target_path(
            self.manager.output_dir,
            filename,
            category,
            destination=destination or None,
        )
        return True, str(next_renamed_path(target)), True

    def _probe_then_confirm(self, url: str, scheduled_at: float) -> None:
        """Probe a regular file URL asynchronously, then request confirmation."""
        self._probe_coordinator.probe_then_confirm(
            url, scheduled_at, metadata_worker_cls=_DownloadMetadataWorker
        )

    def _fallback_download_metadata(self, url: str, probe_error: str = "") -> dict[str, object]:
        return self._probe_coordinator.fallback_download_metadata(url, probe_error)

    def _on_download_metadata_probed(self, metadata: dict) -> None:
        assets = metadata.get("assets")
        if isinstance(assets, list) and len(assets) > 1 and self._pending_confirmation:
            self._open_page_grabber(metadata, assets)
            return
        self._show_pending_confirmation(metadata)

    def _open_page_grabber(self, metadata: dict, assets: list) -> None:
        """Let the user pick which of several page assets to download."""
        from download_manager.ui.page_grabber_dialog import PageGrabberDialog

        pending = self._pending_confirmation or {}
        scheduled_at = float(cast(float, pending.get("scheduled_at", 0.0)))
        page_title = str(metadata.get("source_domain") or "this page")
        dialog = PageGrabberDialog(assets, self, page_title=page_title)
        self._pending_confirmation = None
        self.metadata_probe_indicator.hide()
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        for asset in dialog.selected_assets():
            asset_url = str(asset.get("url") or "")
            if not asset_url:
                continue
            category = str(asset.get("category") or "General")
            filename = sanitize_filename(str(asset.get("filename") or filename_from_url(asset_url)))
            destination = str(
                Path(self.manager.output_dir) / "Aurelia Download Manager" / category / filename
            )
            self._queue_url(
                asset_url,
                scheduled_at,
                "",
                "",
                "",
                destination=destination,
                category=category,
            )

    def _on_download_metadata_probe_failed(self, error: str) -> None:
        pending = self._pending_confirmation
        if pending is None:
            return
        url = str(pending["url"])
        self._show_pending_confirmation(self._fallback_download_metadata(url, error))

    def _discard_active_worker(self, worker: QObject) -> None:
        """Drop a finished probe from the strong-reference keeper list."""
        with contextlib.suppress(ValueError):
            self._active_workers.remove(worker)

    def _clear_download_metadata_worker(self) -> None:
        worker = self._metadata_worker
        self._metadata_worker = None
        self.metadata_probe_indicator.hide()
        if worker is not None:
            worker.deleteLater()

    def _show_pending_confirmation(self, metadata: dict[str, object]) -> None:
        pending = self._pending_confirmation
        self._pending_confirmation = None
        if pending is None:
            return
        self._show_download_confirmation(
            str(pending["url"]),
            float(cast(float, pending["scheduled_at"])),
            metadata,
            str(pending["media_format"]),
            str(pending["convert_profile"]),
            str(pending["convert_quality"]),
        )

    def _show_download_confirmation(
        self,
        url: str,
        scheduled_at: float,
        metadata: dict[str, object],
        media_format: str,
        convert_profile: str,
        convert_quality: str,
    ) -> None:
        self._probe_coordinator.show_download_confirmation(
            url,
            scheduled_at,
            metadata,
            media_format,
            convert_profile,
            convert_quality,
            confirmation_dialog_cls=DownloadConfirmationDialog,
            category_options=CATEGORY_OPTIONS[1:],
        )

    def _probe_then_queue(self, url: str, scheduled_at: float) -> None:
        """Probe *url* for renditions, then ask which one to fetch."""
        self._probe_coordinator.probe_then_queue(
            url, scheduled_at, probe_worker_cls=_FormatProbeWorker
        )

    def _on_probe_dismissed(self) -> None:
        """User pressed Cancel on the spinner; still download, just skip the picker."""
        self._probe_dismissed = True
        self._close_probing_dialog()

    def _close_probing_dialog(self) -> None:
        if self._probing_dialog is not None:
            self._probing_dialog.close()
            self._probing_dialog.deleteLater()
            self._probing_dialog = None

    def _clear_probing_ui(self) -> None:
        worker = self.sender()
        if not isinstance(worker, _FormatProbeWorker):
            return
        self._probe_workers.pop(worker.request_id, None)
        if str(worker.request_id) == str(self._probe_request_id):
            self._probe_worker = None
            self._close_probing_dialog()

    def _media_download_metadata(
        self,
        url: str,
        result: dict[str, object],
        formats: list[dict[str, object]],
        selector: str,
        convert_profile: str,
    ) -> dict[str, object]:
        return self._probe_coordinator.media_download_metadata(
            url, result, formats, selector, convert_profile
        )

    def _on_formats_probed(
        self, url: str, request_id: str | int, result: dict[str, object]
    ) -> None:
        self._probe_coordinator.on_formats_probed(
            url, request_id, result, picker_dialog_cls=FormatPickerDialog
        )

    def _on_formats_failed(self, url: str, request_id: str | int, error: str) -> None:
        """Probing failed. Fall back to the default rendition."""
        self._probe_coordinator.on_formats_failed(url, request_id, error)

    def choose_destination(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self, tr("dialog.choose_directory"), self.manager.output_dir
        )
        if not selected:
            return
        self.manager.output_dir = str(Path(selected).resolve())
        Path(self.manager.output_dir).mkdir(parents=True, exist_ok=True)
        self.config_manager.set("download.output_directory", self.manager.output_dir)
        self.config_manager.save()
        self.destination_label.setText(
            Path(self.manager.output_dir).name or self.manager.output_dir
        )
        self.destination_label.setToolTip(self.manager.output_dir)
        self.status_label.setText(tr("status.folder_updated"))

    def import_urls(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self, tr("dialog.import_urls"), str(Path.home()), "Text files (*.txt *.csv)"
        )
        if not file_path:
            return
        scheduled_at = self._scheduled_start_time()
        auto_start = self._auto_start_downloads()
        with open(file_path, encoding="utf-8") as handle:
            for line in handle:
                candidate = line.strip()
                if (
                    candidate
                    and candidate.startswith("http")
                    and not (
                        self.queue.duplicate_detection
                        and self.queue.has_url(
                            candidate,
                            media_format="",
                            convert_profile="",
                            convert_quality="",
                        )
                    )
                    and not (
                        self.queue.duplicate_detection
                        and self.queue.has_existing_file(candidate, self.manager.output_dir)
                    )
                ):
                    try:
                        self.queue.add_url(
                            candidate, scheduled_at=scheduled_at, auto_start=auto_start
                        )
                    except ValueError:
                        continue
        self.status_label.setText(tr("status.urls_imported"))
        self._render_queue()
        self._start_auto_items()

    def open_site_grabber(self) -> None:
        from download_manager.ui.site_grabber_dialog import SiteGrabberDialog

        dialog = SiteGrabberDialog(self)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        for url in dialog.selected_urls():
            self._enqueue_url(url)

    def open_batch_download(self) -> None:
        from download_manager.ui.batch_download_dialog import BatchDownloadDialog

        dialog = BatchDownloadDialog(self)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        for url in dialog.get_urls():
            self._enqueue_url(url)

    def _enqueue_url(self, url: str) -> None:
        with contextlib.suppress(Exception):
            self._queue_url(url, self._scheduled_start_time(), "")

    def resume_unfinished_downloads(self) -> None:
        resumed = self.queue.resume_incomplete_items()
        self.status_label.setText(tr("status.resumed_items", count=len(resumed)))
        self._render_queue()

    def retry_failed(self) -> None:
        retried = self.queue.requeue_failed_items()
        self.status_label.setText(tr("status.requeued_items", count=len(retried)))
        self._render_queue()

    def pause_queue(self) -> None:
        self.queue.pause_all()
        self.status_label.setText(tr("status.queue_paused"))
        self._render_queue()

    def resume_queue(self) -> None:
        self.queue.resume_all()
        self.status_label.setText(tr("status.queue_resumed"))
        self._render_queue()

    def remove_selected(self) -> None:
        row = self.queue_list.currentRow()
        if row < 0:
            self.status_label.setText(tr("status.select_item"))
            return
        visible = self._visible_items()
        if row >= len(visible):
            return
        self.queue.remove_status(visible[row])
        self.status_label.setText(tr("status.item_removed"))
        self._render_queue()
        if self.queue_list.count() > 0:
            next_row = min(row, self.queue_list.count() - 1)
            self.queue_list.setCurrentRow(next_row)
            self.queue_list.setFocus(Qt.FocusReason.OtherFocusReason)
        elif self.queue_empty_widget.isVisible():
            self.queue_empty_action.setFocus(Qt.FocusReason.OtherFocusReason)

    def clear_queue(self) -> None:
        self.queue.clear()
        self.status_label.setText(tr("status.queue_cleared"))
        self._render_queue()

    def clear_completed(self) -> None:
        """Drop every finished item, leaving queued and running work untouched."""
        completed = [item for item in self.queue.items if item.is_complete]
        if not completed:
            self.status_label.setText(tr("status.nothing_to_clear"))
            return
        if not self._confirm(tr("confirm.remove_completed"), tr("context.remove")):
            return
        for item in completed:
            self.queue.remove_status(item)
        self.status_label.setText(tr("status.completed_removed", count=len(completed)))
        self._render_queue()

    def remove_failed(self) -> None:
        """Drop every item that ended in an error."""
        failed = [item for item in self.queue.items if item.error]
        if not failed:
            self.status_label.setText(tr("status.no_failed_items"))
            return
        if not self._confirm(tr("confirm.remove_failed"), tr("context.remove")):
            return
        for item in failed:
            self.queue.remove_status(item)
        self.status_label.setText(tr("status.failed_removed", count=len(failed)))
        self._render_queue()

    def start_all_action(self) -> None:
        self.start_queue(include_scheduled=True)

    def _confirm(self, message: str, title: str) -> bool:
        answer = QMessageBox.question(
            self,
            title,
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _selected_item(self) -> DownloadStatus | None:
        row = self.queue_list.currentRow()
        visible = self._visible_items()
        if 0 <= row < len(visible):
            return visible[row]
        return None

    def copy_selected_url(self) -> None:
        status = self._selected_item()
        if status is None:
            self.status_label.setText(tr("status.select_item"))
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(status.url)
        self.status_label.setText(tr("status.url_copied"))
        self._show_toast(tr("status.url_copied"))

    def open_selected_file(self) -> None:
        status = self._selected_item()
        if status is None or not status.destination:
            self.status_label.setText(tr("status.select_item"))
            return
        path = Path(status.destination)
        if not path.exists():
            self.status_label.setText(tr("status.file_missing", path=path.name))
            return
        if QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.status_label.setText(tr("status.ready") + f": {path.name}")

    def open_selected_folder(self) -> None:
        status = self._selected_item()
        target = (
            Path(status.destination)
            if status and status.destination
            else Path(self.manager.output_dir)
        )
        if target.is_file():
            target = target.parent
        if not target.is_dir():
            self.status_label.setText(tr("status.folder_missing", path=target.name))
            return
        if QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
            self.status_label.setText(tr("status.ready") + f": {target.name}")

    def set_priority(self, status: DownloadStatus, priority: int) -> None:
        status.priority = int(priority)
        self.queue.save_to_file(self.queue.storage_path)
        self._render_queue()

    def move_item(self, status: DownloadStatus | None, direction: int) -> None:
        """Move one queued item toward the front or back of priority order."""
        if status is None or status not in self.queue.items or self._sort_key != SORT_PRIORITY:
            return
        ordered = self.queue.ordered_items()
        index = ordered.index(status)
        target_index = index + (-1 if direction < 0 else 1)
        if target_index < 0 or target_index >= len(ordered):
            return
        ordered.insert(target_index, ordered.pop(index))
        for position, item in enumerate(ordered):
            item.priority = len(ordered) - position
        self.queue.save_to_file(self.queue.storage_path)
        self._render_queue()

    def _show_queue_context_menu(self, position: QPoint) -> None:
        """Right-click menu for the row under the cursor, or the current row."""
        index = self.queue_list.indexAt(position)
        if index.isValid():
            self.queue_list.setCurrentIndex(index)
        status = self._selected_item()
        if status is None:
            return
        self._build_queue_context_menu(status).exec(
            self.queue_list.viewport().mapToGlobal(position)
        )

    def _build_queue_context_menu(self, status: DownloadStatus) -> QMenu:
        """Assemble the context menu for *status*.

        Separated from the popup so the contents can be asserted without a
        blocking ``QMenu.exec``.
        """
        menu = QMenu(self)
        if status.is_complete:
            menu.addAction(tr("context.open_file"), self.open_selected_file)
            menu.addAction(tr("context.open_folder"), self.open_selected_folder)
            source = Path(status.destination) if status.destination else None
            profile_keys = ("mp4", "mp3", "mkv", "avi", "wav")
            available_profiles = (
                {
                    profile.key: profile
                    for profile in suggest_profiles(source)
                    if profile.key in profile_keys
                }
                if source is not None and source.is_file()
                else {}
            )
            if available_profiles:
                convert_menu = menu.addMenu(tr("context.convert_format"))
                for profile_key in profile_keys:
                    profile = available_profiles.get(profile_key)
                    if profile is not None:
                        convert_menu.addAction(
                            ConvertDialog.profile_label_for(profile),
                            functools.partial(self._start_context_conversion, status, profile_key),
                        )
            menu.addSeparator()
        elif status.is_running:
            menu.addAction(tr("context.pause"), lambda: self._pause_single(status))
        else:
            menu.addAction(tr("context.start"), lambda: self._resume_single(status))
            if status.error:
                menu.addAction(tr("context.retry"), lambda: self._retry_single(status))
        if status.is_paused or status.error:
            menu.addAction(
                tr("context.refresh_address"),
                lambda: self._refresh_download_address(status),
            )
        menu.addAction(tr("context.copy_url"), lambda: self._copy_item_url(status))
        menu.addSeparator()

        ordered = self.queue.ordered_items()
        if status in ordered:
            position = ordered.index(status)
            move_up = menu.addAction(tr("context.move_up"), lambda: self.move_item(status, -1))
            move_up.setEnabled(position > 0 and self._sort_key == SORT_PRIORITY)
            move_down = menu.addAction(tr("context.move_down"), lambda: self.move_item(status, 1))
            move_down.setEnabled(position < len(ordered) - 1 and self._sort_key == SORT_PRIORITY)
            menu.addSeparator()

        # The caller already moved the current row onto this item, so the
        # file/folder actions read the selection instead of taking an argument.
        priority_menu = menu.addMenu(tr("context.set_priority"))
        for label_key, value in (
            ("context.priority_high", 50),
            ("context.priority_normal", 0),
            ("context.priority_low", -50),
        ):
            priority_menu.addAction(
                tr(label_key), functools.partial(self.set_priority, status, value)
            )

        menu.addSeparator()
        menu.addAction(tr("context.remove"), lambda: self._remove_single(status))
        return menu

    def _start_context_conversion(self, status: DownloadStatus, profile: str) -> None:
        source = Path(status.destination) if status.destination else None
        if not status.is_complete or source is None or not source.is_file():
            return

        task = _FormatConversionTask(source, profile)
        self._format_conversion_tasks.add(task)
        task.signals.succeeded.connect(self._on_context_conversion_succeeded)
        task.signals.failed.connect(self._on_context_conversion_failed)
        task.signals.finished.connect(self._forget_context_conversion_task)
        self.status_label.setText(tr("details.convert_running"))
        QThreadPool.globalInstance().start(task)

    def _on_context_conversion_succeeded(self, path: str) -> None:
        self.status_label.setText(tr("details.convert_done", name=Path(path).name))
        self._completion_sound.play()

    def _on_context_conversion_failed(self, error: str) -> None:
        self.status_label.setText(tr("details.convert_failed", error=error))

    def _forget_context_conversion_task(self, task: object) -> None:
        if isinstance(task, _FormatConversionTask):
            self._format_conversion_tasks.discard(task)

    def _copy_item_url(self, status: DownloadStatus) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(status.url)
        self.status_label.setText(tr("status.url_copied"))
        self._show_toast(tr("status.url_copied"))

    def _retry_single(self, status: DownloadStatus) -> None:
        if self.queue.should_retry(status):
            status.retry_count += 1
            status.error = ""
            status.is_paused = False
            status.is_running = False
            self.queue.save_to_file(self.queue.storage_path)
        self._render_queue()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if hasattr(event, "mimeData") and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        if hasattr(event, "mimeData") and event.mimeData().hasUrls():
            scheduled_at = self._scheduled_start_time()
            auto_start = self._auto_start_downloads()
            dropped: DownloadStatus | None = None
            for url in event.mimeData().urls():
                candidate = url.toString()
                if candidate and not (
                    self.queue.duplicate_detection
                    and self.queue.has_url(
                        candidate,
                        media_format="",
                        convert_profile="",
                        convert_quality="",
                    )
                ):
                    try:
                        dropped = self.queue.add_url(
                            candidate, scheduled_at=scheduled_at, auto_start=auto_start
                        )
                    except ValueError:
                        continue
            event.acceptProposedAction()
            self.status_label.setText(tr("status.urls_queued"))
            self._render_queue()
            if dropped is not None:
                # A dropped link is as deliberate as choosing a rendition, so the
                # panel opens the same way.
                self._show_download_popup(dropped)
            self._start_auto_items()

    def start_queue(self, include_scheduled: bool = False) -> None:
        if not self.queue.items:
            self.status_label.setText(tr("status.queue_empty"))
            return
        if self._runner_thread is not None and self._runner_thread.is_alive():
            self._forced_ready_status_ids.update(
                id(item) for item in self.queue.ready_items(include_scheduled=include_scheduled)
            )
            self.status_label.setText(tr("status.engine_active"))
            self.status_label.setProperty("state", "processing")
            self.status_label.style().unpolish(self.status_label)
            self.status_label.style().polish(self.status_label)
            return
        self.status_label.setText(tr("status.engine_active"))
        self.status_label.setProperty("state", "processing")
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)
        self._runner_thread = threading.Thread(
            target=self._run_queue, args=(include_scheduled,), daemon=True
        )
        self._runner_thread.start()

    def _run_queue(
        self,
        include_scheduled: bool = False,
        forced_status_id: int | None = None,
    ) -> None:
        """Run queued items continuously, accepting new items as they arrive."""
        from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait

        concurrent_limit = getattr(self.manager, "max_concurrent_downloads", 16)
        executor = ThreadPoolExecutor(max_workers=concurrent_limit, thread_name_prefix="AureliaDL")
        try:
            running_futures: dict[Future, DownloadStatus] = {}

            def run_single(item: DownloadStatus) -> str:
                return self.queue._execute_single(self.manager, item, self.manager.output_dir)

            def submit_item(item: DownloadStatus) -> None:
                item.is_running = True
                item.is_paused = False
                future = executor.submit(run_single, item)
                running_futures[future] = item

            while not self._shutting_down:
                # Submit new ready items up to concurrency limit. A forced item
                # keeps popup Start item-specific even while the normal runner is busy.
                all_ready = self.queue.ready_items(include_scheduled=include_scheduled)
                forced_status_ids = set(self._forced_ready_status_ids)
                if forced_status_id is not None:
                    forced_status_ids.add(forced_status_id)
                forced_ready = [item for item in all_ready if id(item) in forced_status_ids]
                ready = forced_ready if forced_status_id is not None or forced_ready else all_ready
                auto_start_changed = False
                for item in ready:
                    if len(running_futures) >= concurrent_limit:
                        break
                    if item.auto_start:
                        item.auto_start = False
                        auto_start_changed = True
                    submit_item(item)
                    self._forced_ready_status_ids.discard(id(item))
                if auto_start_changed:
                    self.queue.save_to_file(self.queue.storage_path)

                if not running_futures:
                    if forced_status_id is not None and not any(
                        id(item) in self._forced_ready_status_ids
                        for item in self.queue.ready_items(include_scheduled=include_scheduled)
                    ):
                        break
                    # Nothing running, nothing ready - wait a bit for new items
                    time.sleep(0.5)
                    continue

                # Wait for at least one download to complete
                done, _ = wait(running_futures.keys(), timeout=0.5, return_when=FIRST_COMPLETED)
                for future in done:
                    item = running_futures.pop(future)
                    try:
                        future.result()
                    except Exception as exc:
                        logger.error("Download failed for %s: %s", item.url, exc)
                        item.error = str(exc)
                        item.is_complete = False
                        item.is_running = False
                    self.queue.save_to_file(self.queue.storage_path)

        finally:
            executor.shutdown(wait=True)
            for item in self.queue.items:
                if item.is_running and not item.is_complete:
                    item.is_running = False
            self.queue.save_to_file(self.queue.storage_path)

    def _auto_start_downloads(self) -> bool:
        """Whether a newly queued URL should begin without pressing Start."""
        return bool(self.config_manager.get("features.auto_start_downloads", False))

    def _auto_resume_incomplete(self) -> bool:
        """Whether interrupted downloads restart when Aurelia opens.

        This is separate from ``auto_start_downloads``: the latter governs links
        that arrive *now*, while this governs items already sitting in the queue
        from a previous session. Both default to off so a launch never resumes
        work the user did not ask for.
        """
        return bool(self.config_manager.get("features.auto_resume_incomplete", False))

    def _start_auto_items(self) -> None:
        """Queue automatic starts on the same bounded runner as manual starts."""
        if self._shutting_down:
            return
        auto_items = self.queue.auto_start_items()
        if not auto_items:
            return
        self._forced_ready_status_ids.update(id(item) for item in auto_items)
        if self._runner_thread is not None and self._runner_thread.is_alive():
            return
        self._runner_thread = threading.Thread(
            target=self._run_queue,
            args=(False, -1),
            daemon=True,
        )
        self._runner_thread.start()

    def open_settings(self) -> None:
        dialog = SettingsDialog(self)
        if dialog.exec() == dialog.DialogCode.Accepted:
            self._apply_settings()

    def _open_browser_capture_settings(self) -> None:
        """Open the settings dialog with the browser capture tab selected."""
        dialog = SettingsDialog(self)
        # Find and select the browser tab
        for i in range(dialog.tabs.count()):
            if dialog.tabs.tabText(i) == dialog.tr("tab.browser"):
                dialog.tabs.setCurrentIndex(i)
                break
        if dialog.exec() == dialog.DialogCode.Accepted:
            self._apply_settings()

    def _apply_theme_mode(self, theme_mode: Mode, *, persist: bool = False) -> str:
        resolved = set_theme(theme_mode)
        self.setStyleSheet(build_stylesheet())
        self.converter_widget.apply_theme()
        if hasattr(self, "details_panel") and hasattr(self.details_panel, "refresh_theme"):
            self.details_panel.refresh_theme()
        if self.settings_widget is not None and hasattr(self.settings_widget, "sync_from_config"):
            self.settings_widget.sync_from_config()
        if self._drop_zone is not None:
            self._drop_zone.apply_theme(resolved)
        self._refresh_telemetry_icons()
        if hasattr(self, "theme_toggle_button"):
            self.theme_toggle_button.setText(
                tr("theme.light") if resolved == "dark" else tr("theme.dark")
            )
        was_blocked = self._theme_action.blockSignals(True)
        self._theme_action.setChecked(resolved == "light")
        self._theme_action.blockSignals(was_blocked)
        if persist:
            appearance = self.config_manager.get_section("appearance")
            appearance["theme"] = resolved
            self.config_manager.update_section("appearance", appearance)
            self.config_manager.save()
        self.settings.setValue("appearance/theme", resolved)
        return resolved

    def _toggle_theme(self) -> None:
        next_mode: Mode = "light" if current_theme() == "dark" else "dark"
        self._apply_theme_mode(next_mode, persist=True)

    def _apply_settings(self) -> None:
        config = self.config_manager.config
        configured_directory = config.get("download", {}).get("output_directory", "~/Downloads")
        output_directory = (
            DEFAULT_DOWNLOAD_DIRECTORY
            if not configured_directory or str(configured_directory) == "~/Downloads"
            else Path(str(configured_directory)).expanduser()
        )
        self.manager.output_dir = str(ensure_download_directory(output_directory).resolve())
        download_config = config.get("download", {})
        network_config = config.get("network", {})
        self.manager.workers = min(32, max(1, int(download_config.get("workers", 16))))
        self.manager.max_concurrent_downloads = max(
            1,
            int(network_config.get("max_concurrent_downloads", 1024)),
        )
        self.manager.chunk_size = max(64 * 1024, int(download_config.get("chunk_size", 262144)))
        self.destination_label.setText(Path(self.manager.output_dir).name)
        self.destination_label.setToolTip(self.manager.output_dir)

        raw_theme = str(config.get("appearance", {}).get("theme", "light") or "light")
        theme_mode: Mode = cast(
            Mode, raw_theme if raw_theme in ("light", "dark", "system") else "light"
        )
        self._apply_theme_mode(theme_mode, persist=False)

        language = config.get("appearance", {}).get("language", "en")
        if language != self.settings.value("appearance/language", "en"):
            self.settings.setValue("appearance/language", language)
            from download_manager.i18n import set_language

            set_language(language)
            self._retranslate_ui()

        self.manager.set_max_download_speed(0)

    def _save_settings(self) -> None:
        """Handle save_requested from SettingsWidget by applying persisted settings."""
        self._apply_settings()

    def _set_light_mode(self, enabled: bool) -> None:
        """Toggle between Enterprise Light mode and Midnight Navy Dark mode."""
        target: Mode = "light" if enabled else "dark"
        self._apply_theme_mode(target, persist=True)

    def _refresh_telemetry_icons(self) -> None:
        # New layout doesn't use telemetry icons in header
        pass

    def _retranslate_ui(self) -> None:
        self.setWindowTitle(f"{tr('app.name')}  v{__version__}")
        self.header_title.setText(tr("app.name"))
        self.header_version.setText(f"v{__version__}")

        navigation_keys = {
            "dashboard": "navigation.dashboard",
            "mediastudio": "navigation.media_studio",
            "browserbridge": "navigation.browser_bridge",
            "settings": "settings.title",
        }
        active_page = "dashboard"
        for nav_id, button in self.nav_buttons.items():
            key = navigation_keys[nav_id]
            text = button.findChild(QLabel, "sidebarNavText")
            if text is not None:
                text.setText(tr(key))
            button.setAccessibleName(tr(key))
            if button.isChecked():
                active_page = nav_id
        self.page_title.setText(tr(navigation_keys[active_page]))
        self.sidebar_dropzone_label.setText(tr("sidebar.drop_zone"))
        self.sidebar_dropzone_label.setToolTip(tr("sidebar.floating_drop_zone"))
        self.sidebar_dropzone_toggle.setAccessibleName(tr("sidebar.floating_drop_zone"))
        self.browser_widget.retranslate()

        self.converter_widget.retranslate()

        if hasattr(self, "_theme_action"):
            self._theme_action.setText(tr("theme.light_mode"))
            self._theme_action.setToolTip(tr("theme.toggle_tooltip"))

        # Update tooltips for new layout buttons
        self.url_field.setPlaceholderText(tr("input.url_placeholder"))
        self.add_button.setToolTip(tr("button.queue_url"))
        for name, key in (
            ("destination_button", "button.choose_folder"),
            ("start_button", "button.start_all"),
            ("pause_button", "button.pause_all"),
            ("resume_button", "button.resume_all"),
            ("remove_button", "button.remove"),
        ):
            btn: QPushButton | None = getattr(self, name, None)
            if btn is not None:
                btn.setToolTip(tr(key))
        self.convert_button.setToolTip(tr("details.convert_button_hint"))
        if hasattr(self, "schedule_checkbox"):
            self.schedule_checkbox.setToolTip(tr("checkbox.schedule_tooltip"))
        clipboard_checkbox = getattr(self, "clipboard_monitor_checkbox", None)
        if clipboard_checkbox is not None:
            clipboard_checkbox.setToolTip(tr("checkbox.clipboard_tooltip"))
        metrics_heading = getattr(self, "_metrics_heading", None)
        if metrics_heading is not None:
            metrics_heading.setText(tr("metrics.heading"))
        self.search_field.setPlaceholderText(tr("search.placeholder"))
        self._retranslate_filter_controls()
        self.status_label.setText(tr("status.ready"))
        self._rebuild_menu_text()
        self._render_queue()

    def _retranslate_filter_controls(self) -> None:
        """Re-label filter tabs and sort options while preserving their values."""
        self.filter_tabs.blockSignals(True)
        current_filter = self.filter_tabs.tabData(self.filter_tabs.currentIndex())
        for index in range(self.filter_tabs.count()):
            key = str(self.filter_tabs.tabData(index))
            self.filter_tabs.setTabText(index, tr(f"filter.{key}"))
        restored_filter = next(
            (
                index
                for index in range(self.filter_tabs.count())
                if self.filter_tabs.tabData(index) == current_filter
            ),
            0,
        )
        self.filter_tabs.setCurrentIndex(restored_filter)
        self.filter_tabs.blockSignals(False)

        current_sort = self.sort_combo.currentData()
        self.sort_combo.blockSignals(True)
        for index in range(self.sort_combo.count()):
            self.sort_combo.setItemText(index, tr(f"sort.{self.sort_combo.itemData(index)}"))
        restored_sort = self.sort_combo.findData(current_sort)
        if restored_sort >= 0:
            self.sort_combo.setCurrentIndex(restored_sort)
        self.sort_combo.blockSignals(False)
        current_category = self.category_combo.currentData()
        self.category_combo.blockSignals(True)
        for index in range(self.category_combo.count()):
            category = str(self.category_combo.itemData(index) or "")
            self.category_combo.setItemText(index, tr(CATEGORY_LABEL_KEYS[category]))
        restored_category = self.category_combo.findData(current_category)
        if restored_category >= 0:
            self.category_combo.setCurrentIndex(restored_category)
        self.category_combo.blockSignals(False)

    def _rebuild_menu_text(self) -> None:
        """Re-label the menu bar in place, keeping every action wired up."""
        labels = (
            tr("menu.file"),
            tr("menu.edit"),
            tr("menu.view"),
            tr("menu.tools"),
            tr("menu.help"),
        )
        for action, label in zip(self.menuBar().actions(), labels, strict=False):
            action.setText(label)

    def check_updates(self) -> None:
        self._update_coordinator.check_updates()

    def _start_update_action(
        self,
        action: Callable[[], object],
        on_success: Callable[[object], object],
    ) -> None:
        self._update_coordinator.start_update_action(action, on_success)

    def _download_and_install_app(self, update_url: str) -> None:
        self._update_coordinator.download_and_install_app(
            update_url,
            message_box_cls=QMessageBox,
            thread_pool_fn=QThreadPool.globalInstance,
        )

    def _update_extractor(self, info: object) -> None:
        self._update_coordinator.update_extractor(info)

    def _version_compare(self, v1: str, v2: str) -> int:
        def parse(v: str) -> tuple[int, ...]:
            return tuple(int(x) for x in v.split("."))

        p1, p2 = parse(v1), parse(v2)
        return (p1 > p2) - (p1 < p2)

    def prepare_for_shutdown(self) -> None:
        if self._shutdown_prepared:
            return
        self._shutdown_prepared = True

        self._allow_close = True
        self.close()
        for timer in self.findChildren(QTimer):
            timer.stop()

        if self.converter_widget._task is not None:
            self.converter_widget.cancel_conversion()
        for worker in tuple(self._probe_workers.values()):
            worker.wait(5000)
        if self._metadata_worker is not None:
            self._metadata_worker.wait(5000)
        self._close_probing_dialog()
        if self._runner_thread is not None and self._runner_thread.is_alive():
            self._runner_thread.join(2.0)

        QThreadPool.globalInstance().waitForDone()
        if self._drop_zone is not None:
            position = self._drop_zone.pos()
            self._save_drop_zone_position(position.x(), position.y())
            self._drop_zone.hide()
            self._drop_zone.deleteLater()
            self._drop_zone = None
        self._tray_manager.prepare_for_shutdown()
        if self._completion_sound is not None:
            self._completion_sound.stop()

        self.hide()
        self.deleteLater()

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._allow_close:
            event.ignore()
            self.hide()
            self._tray_manager.show()
            return

        # A QThread destroyed while running aborts the process.
        for worker in tuple(self._probe_workers.values()):
            worker.wait(5000)
        if self._metadata_worker is not None:
            self._metadata_worker.wait(5000)
        self._close_probing_dialog()
        self.refresh_timer.stop()
        self._shutting_down = True
        self.queue.pause_all()
        runner = self._runner_thread
        if runner is not None and runner.is_alive():
            runner.join(5.0)
        event.accept()

    def quit_application(self) -> None:
        self._allow_close = True
        self.close()
        QApplication.quit()

    def open_browser_setup(self) -> None:
        """Open the browser extension setup guide dialog."""
        from download_manager.browser_setup import (
            bridge_is_running,
            browser_guides,
            install_extension_files,
            show_setup_guide,
        )

        extension_dir = install_extension_files()
        guides = browser_guides()
        bridge_running = bridge_is_running()
        show_setup_guide(extension_dir, guides, bridge_running, parent=self)

    def open_browser_guide(self) -> None:
        """Open the browser extension guide dialog (alias for open_browser_setup)."""
        self.open_browser_setup()


def _initial_extent(available: int, minimum: int, preferred: int, margin: int) -> int:
    """Pick a starting size for one axis that always fits the display.

    A large screen gets the preferred size rather than filling every pixel: an
    over-wide queue window puts the details panel miles from the list. A small
    screen gets everything the display can spare, and never less than what fits,
    because a window taller than the work area has to be dragged to be usable.
    """
    if available <= 0:
        return max(1, minimum)
    return max(1, min(preferred, max(minimum, available - margin)))


def _can_raise_window() -> bool:
    """Qt offscreen and some plugin surfaces do not implement raise()."""
    platform = os.environ.get("QT_QPA_PLATFORM", "").lower()
    return platform not in {"offscreen", "minimal", "null"}


def _safe_raise(widget: QWidget) -> None:
    if widget.isVisible() and _can_raise_window():
        widget.raise_()


def _start_in_tray(argv: list[str] | None = None) -> bool:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--minimized", "--tray", action="store_true", dest="minimized")
    args, _ = parser.parse_known_args(sys.argv[1:] if argv is None else argv)
    return bool(args.minimized)


def _set_windows_app_user_model_id() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Aurelia.DownloadManager")
    except (AttributeError, OSError):  # pragma: no cover - defensive Windows fallback
        logger.debug("Could not set the Windows AppUserModelID", exc_info=True)


def launch_app() -> None:
    from download_manager.updater import prioritize_extractor_plugins

    prioritize_extractor_plugins()
    start_minimized = _start_in_tray()
    os.environ.setdefault("QT_LOGGING_RULES", "qt.gui.fonts=false")
    _set_windows_app_user_model_id()
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication([])
    app.setApplicationName("AureliaDownloadManager")
    app.setApplicationDisplayName("Aurelia Download Manager")
    app.setQuitOnLastWindowClosed(False)
    instance_guard = SingleInstanceGuard(parent=app)
    if not instance_guard.acquire():
        return
    from download_manager.resources import bundled_font_paths, resource_path

    font_family = "Segoe UI"
    bundled_family = ""
    for font_path in bundled_font_paths():
        font_id = QFontDatabase.addApplicationFont(str(font_path))
        families = QFontDatabase.applicationFontFamilies(font_id)
        if families:
            bundled_family = bundled_family or families[0]

    windows_font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "segoeui.ttf"
    if windows_font.is_file():
        QFontDatabase.addApplicationFont(str(windows_font))
    if not QFontDatabase.hasFamily(font_family):
        font_family = (
            bundled_family
            or QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).family()
        )
    app.setFont(QFont(font_family))
    # Qt 6 always enables high-DPI scaling and high-DPI pixmaps, and both
    # attributes have to be set before the QApplication exists, so there is
    # nothing to do here.
    app.setStyle("Fusion")
    splash: QSplashScreen | None = None
    if not start_minimized:
        splash = QSplashScreen(QPixmap(str(asset_path("splash.svg"))))
        splash.showMessage(
            "Loading queue and browser integration...",
            Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter,
            QColor("#c7cbd4"),
        )
        splash.show()
        app.processEvents()

    primary_screen = app.primaryScreen()
    actual_dpi = primary_screen.logicalDotsPerInch()
    set_scale_factor(scale_factor_for(actual_dpi))
    logger.info("DPI scale factor: %.2fx  (%.0f DPI)", scale_factor(), actual_dpi)

    setup_config = ConfigManager()
    configured_theme = str(setup_config.get("appearance.theme", "light") or "light")
    set_theme(
        cast(Mode, configured_theme if configured_theme in ("light", "dark", "system") else "light")
    )
    _application_stylesheet = build_stylesheet()
    app.setStyleSheet(_application_stylesheet)

    app_icon_path = resource_path("Aurelia.ico")
    app_icon = QIcon(str(app_icon_path))
    if app_icon.isNull():
        app_icon = QIcon(asset_path("download-manager.svg"))
    app.setWindowIcon(app_icon)

    from download_manager.capture_registry import CaptureRegistry
    from download_manager.ui.about_dialog import EulaAcceptanceDialog

    capture_registry = CaptureRegistry()
    eula_accepted = bool(setup_config.get("eula_accepted", False))
    eula_accepted = eula_accepted or capture_registry.is_eula_accepted()
    if not eula_accepted:
        eula_dialog = EulaAcceptanceDialog()
        if eula_dialog.exec() != EulaAcceptanceDialog.DialogCode.Accepted:
            if splash is not None:
                splash.close()
            return
        capture_registry.accept_eula("1.0")
        setup_config.set("eula_accepted", True)
        setup_config.set("eula_version", "1.0")
        setup_config.save()

    start_background_bridge()

    # First-run setup: show the glassmorphism onboarding dialog once. It runs
    # modally before the main window appears so setup answers are recorded
    # before any downloads can be queued.
    if not bool(setup_config.get("setup.completed", False)):
        setup_dialog = SetupDialog(setup_config)
        setup_dialog.exec()

    screen_geom = primary_screen.availableGeometry()
    window = DownloadWindow()
    window_holder = [window]
    instance_guard.activated.connect(window.show_from_tray)
    # Every bound below is clamped to the screen as well as scaled: on a small
    # display a scaled minimum would be larger than the desktop, which leaves a
    # window the user cannot fit on screen at all.
    minimum_width = min(BP_MIN_WIDTH, screen_geom.width())
    minimum_height = min(BP_MIN_HEIGHT, screen_geom.height())
    window.setMinimumSize(minimum_width, minimum_height)
    window.resize(
        _initial_extent(screen_geom.width(), minimum_width, scale(1280), scale(80)),
        _initial_extent(screen_geom.height(), minimum_height, scale(760), scale(48)),
    )

    if start_minimized:
        if splash is not None:
            splash.close()
    else:
        window.show()
        window.activateWindow()
        _safe_raise(window)
        if splash is not None:
            splash.finish(window)
        QTimer.singleShot(
            0,
            lambda: (
                window.show_pending_first_run_tour()  # noqa: F821
                if (shiboken6.isValid(window) if shiboken6 else True)  # noqa: F821
                else None
            ),
        )  # noqa: F821

    def prepare_for_shutdown() -> None:
        for managed_window in window_holder:
            managed_window.prepare_for_shutdown()
        QThreadPool.globalInstance().waitForDone()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        instance_guard.close()
        instance_guard.deleteLater()
        gc.collect()

    app.aboutToQuit.connect(prepare_for_shutdown)
    app.exec()
    window_holder.clear()
    del window
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    gc.collect()
