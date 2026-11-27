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
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlencode, urlsplit

try:
    import shiboken6
except ImportError:  # pragma: no cover - shiboken6 is always present with PySide6
    shiboken6 = None  # type: ignore[assignment]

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
    QSizePolicy,
    QSplashScreen,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from download_manager.__version__ import __version__
from download_manager.browser_setup import bridge_is_running, start_background_bridge
from download_manager.capture_inbox import drain_captures, touch_heartbeat
from download_manager.capture_registry import CaptureRegistry
from download_manager.categories import category_directory, category_for_url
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
from download_manager.progress import format_bytes, format_eta, format_speed
from download_manager.single_instance import SingleInstanceGuard
from download_manager.sound_notifier import CompletionSoundNotifier
from download_manager.ui.about_dialog import LicenseDialog
from download_manager.ui.convert_dialog import ConvertDialog
from download_manager.ui.converter_widget import MediaConverterWidget
from download_manager.ui.details_panel import DownloadDetailsPanel
from download_manager.ui.download_confirmation_dialog import DownloadConfirmationDialog
from download_manager.ui.download_popup import DownloadPopup
from download_manager.ui.download_row import DownloadRow
from download_manager.ui.duplicate_dialog import DuplicateWarningDialog
from download_manager.ui.format_dialog import FormatPickerDialog, FormatProbingDialog
from download_manager.ui.onboarding_dialog import OnboardingDialog
from download_manager.ui.page_grabber_dialog import PageGrabberDialog
from download_manager.ui.playlist_dialog import PlaylistDialog
from download_manager.ui.scheduler_dialog import SchedulerDialog
from download_manager.ui.settings_dialog import SettingsDialog
from download_manager.ui.setup_dialog import SetupDialog
from download_manager.ui.shutdown_dialog import ShutdownCountdownDialog
from download_manager.ui.theme import (
    SCALE_EPSILON,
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
    tinted_icon_pixmap,
)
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

    probed = Signal(str, "qint64", dict)
    failed = Signal(str, "qint64", str)

    def __init__(self, manager: DownloadManager, url: str, request_id: int) -> None:
        super().__init__()
        self._manager = manager
        self._url = url
        self._request_id = request_id

    @property
    def request_id(self) -> int:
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
        self.manager = DownloadManager(
            output_dir=output_directory,
            workers=int(download_config.get("workers", 16)),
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
        set_theme("light")
        self._clipboard_monitor_enabled = bool(
            self.settings.value("downloads/monitor_clipboard", False)
        )
        self.manager.set_max_download_speed(0)

        # Initialize language from config
        language = self.config_manager.get("appearance.language", "en")
        set_language(language)
        self.settings.setValue("appearance/language", language)

        self._runner_thread: threading.Thread | None = None
        self._shutting_down = False
        self._shutdown_prepared = False
        self._format_conversion_tasks: set[_FormatConversionTask] = set()
        self._download_popup: DownloadPopup | None = None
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
        self._toast_until = 0.0
        self._capture_registry = CaptureRegistry()
        self._usage_store = UsageStore()
        self._update_tasks: set[object] = set()
        self._completion_action = str(self.config_manager.get("features.completion_action", "none"))
        self._completion_was_active = False
        self._scheduler_enabled = bool(self.config_manager.get("scheduler.enabled", False))
        self._scheduler_start = str(self.config_manager.get("scheduler.start_time", "01:00"))
        self._scheduler_stop = str(self.config_manager.get("scheduler.stop_time", "06:00"))
        self._scheduler_inside_window = False
        self._completion_was_active = False

        from download_manager.resources import resource_path

        icon_path_main = resource_path("download_manager", "assets", "download-manager.svg")
        self.setWindowIcon(QIcon(str(icon_path_main)))
        self.setWindowTitle(f"{tr('app.name')}  v{__version__}")

        self._build_ui()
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
        self._probe_workers: dict[int, _FormatProbeWorker] = {}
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
        """Restart the capture bridge if it stopped answering.

        The probe runs on its own thread: it is an HTTP request with a timeout,
        and the GUI thread must stay free to paint while the app sits in the
        tray.
        """
        if not self._bridge_check_lock.acquire(blocking=False):
            return

        def check_bridge() -> None:
            try:
                self._ensure_bridge()
            except Exception as exc:
                logger.warning("Could not check or restart the browser bridge: %s", exc)
            finally:
                self._bridge_check_lock.release()

        try:
            threading.Thread(target=check_bridge, daemon=True).start()
        except Exception as exc:
            self._bridge_check_lock.release()
            logger.warning("Could not start browser bridge watchdog check: %s", exc)

    def _ensure_bridge(self) -> None:
        if bridge_is_running(timeout=BRIDGE_PROBE_TIMEOUT_SECONDS):
            self._bridge_misses = 0
            return
        self._bridge_misses += 1
        # Back off after the first miss: a machine that is still booting, or a
        # service that cannot bind at all, must not be respawned every tick.
        if self._bridge_misses > BRIDGE_RESTART_ATTEMPTS:
            return
        logger.info("Capture bridge did not answer; starting it again")
        start_background_bridge()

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

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("CentralCanvas")
        root = QVBoxLayout(central)
        self._root_layout = root
        root.setContentsMargins(scale(14), scale(10), scale(14), scale(10))
        root.setSpacing(scale(10))

        # ========================================================================
        # 1. TOP HEADER BAR — compact application chrome
        # ========================================================================
        self.top_header = QFrame()
        self.top_header.setObjectName("TopHeaderBar")
        self.top_header.setFixedHeight(scale(56))
        header_layout = QHBoxLayout(self.top_header)
        header_layout.setContentsMargins(scale(16), 0, scale(16), 0)
        header_layout.setSpacing(scale(16))

        # --- Left: Brand ---
        brand_layout = QHBoxLayout()
        brand_layout.setSpacing(scale(10))
        brand_layout.setContentsMargins(0, 0, 0, 0)
        self.header_icon = QLabel()
        self.header_icon.setObjectName("headerIcon")
        self.header_icon.setPixmap(
            QIcon(icon_path("download-manager")).pixmap(QSize(scale(28), scale(28)))
        )
        self.header_icon.setFixedSize(scale(28), scale(28))
        brand_layout.addWidget(self.header_icon)

        self.header_title = QLabel("Aurelia Download Manager")
        self.header_title.setObjectName("brandTitle")
        self.title_label = self.header_title
        brand_layout.addWidget(self.header_title)

        self.header_version = QLabel(f"v{__version__}")
        self.header_version.setObjectName("brandVersion")
        self.brand_version_label = self.header_version
        brand_layout.addWidget(self.header_version)
        header_layout.addLayout(brand_layout)

        # --- Center: Module Tabs (Icon above Text, 3uTools Style) ---
        self.module_tabs = QTabBar()
        self.module_tabs.setObjectName("ModuleTabs")
        self.module_tabs.setExpanding(False)
        self.module_tabs.setUsesScrollButtons(False)
        self.module_tabs.setDrawBase(False)
        modules = [
            (tr("navigation.downloads"), "download", 0),
            (tr("navigation.converter"), "play", 1),
            (tr("browser.module"), "search", 2),
            (tr("settings.title"), "settings", 3),
        ]
        for label, icon_name, _idx in modules:
            tab_idx = self.module_tabs.addTab("")
            tab_widget = QWidget()
            tab_widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            tab_widget.setStyleSheet("background: transparent; border: none;")
            tab_layout = QVBoxLayout(tab_widget)
            tab_layout.setContentsMargins(0, scale(4), 0, scale(4))
            tab_layout.setSpacing(scale(2))
            tab_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            icon_label = QLabel()
            icon_label.setStyleSheet("background: transparent; border: none;")
            icon_label.setPixmap(tinted_icon_pixmap(icon_name, 20, "#FFFFFF"))
            icon_label.setFixedSize(scale(22), scale(22))
            icon_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            text_label = QLabel(label)
            text_label.setStyleSheet("background: transparent; border: none; color: #FFFFFF;")
            text_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            text_label.setFont(QFont("Segoe UI", 10))
            tab_layout.addWidget(icon_label)
            tab_layout.addWidget(text_label)
            self.module_tabs.setTabButton(tab_idx, QTabBar.ButtonPosition.LeftSide, tab_widget)
        self.module_tabs.setCurrentIndex(0)
        self.module_tabs.currentChanged.connect(self._switch_workspace)
        header_layout.addWidget(self.module_tabs, 1, Qt.AlignmentFlag.AlignHCenter)

        # --- Right: Status Pill + Drop Zone Toggle ---
        right_layout = QHBoxLayout()
        right_layout.setSpacing(scale(10))
        right_layout.setContentsMargins(0, 0, 0, 0)

        self.status_label = QLabel(tr("status.ready"))
        self.status_label.setObjectName("systemStatus")
        right_layout.addWidget(self.status_label)

        self.drop_zone_button = QPushButton(tr("drop_zone.show"))
        self.drop_zone_button.setObjectName("dropZoneToggle")
        self.drop_zone_button.setCheckable(True)
        self.drop_zone_button.setChecked(
            bool(self.database.get_setting("drop_zone_visible", False))
        )
        self.drop_zone_button.setProperty("iconic", "true")
        self.drop_zone_button.setIcon(QIcon(icon_path("folder")))
        self.drop_zone_button.setIconSize(QSize(scale(14), scale(14)))
        self.drop_zone_button.clicked.connect(self._toggle_drop_zone)
        right_layout.addWidget(self.drop_zone_button)
        header_layout.addLayout(right_layout)

        # ========================================================================
        # 2. BAR 1 — QUICK URL & DESTINATION CARD
        # ========================================================================
        self.url_card = QFrame()
        self.url_card.setObjectName("UrlCard")
        self.url_card.setFixedHeight(scale(56))
        url_layout = QHBoxLayout(self.url_card)
        url_layout.setContentsMargins(scale(12), 0, scale(12), 0)
        url_layout.setSpacing(scale(8))

        self.url_field = QLineEdit()
        self.url_field.setObjectName("urlField")
        self.url_field.setPlaceholderText(tr("input.url_placeholder"))
        self.url_field.setClearButtonEnabled(True)
        self.url_field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.url_field.setMinimumWidth(scale(140))
        self.url_field.setFixedHeight(scale(36))
        self.url_field.setMinimumWidth(scale(120))
        self.url_field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        url_layout.addWidget(self.url_field, 1)

        self.add_button = QPushButton(tr("button.queue_url"))
        self.add_button.setObjectName("PrimaryBtn")
        self.add_button.setIcon(QIcon(icon_path("download")))
        self.add_button.setIconSize(QSize(scale(16), scale(16)))
        self.add_button.setMinimumHeight(scale(36))
        self.add_button.setAccessibleName(tr("button.queue_url"))
        self.add_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        url_layout.addWidget(self.add_button)

        self.destination_button = QPushButton(tr("button.choose_folder"))
        self.destination_button.setIcon(QIcon(icon_path("folder")))
        self.destination_button.setIconSize(QSize(scale(16), scale(16)))
        self.destination_button.setFixedHeight(scale(36))
        self.destination_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.destination_button.setProperty("class", "proButtonSecondary")
        url_layout.addWidget(self.destination_button)

        self.destination_label = QLabel(
            Path(self.manager.output_dir).name or str(Path(self.manager.output_dir))
        )
        self.destination_label.setToolTip(self.manager.output_dir)
        self.destination_label.setObjectName("destinationLabel")
        self.destination_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.destination_label.setMinimumWidth(scale(100))
        self.destination_label.setMaximumWidth(scale(220))
        url_layout.addWidget(self.destination_label)

        self.scheduler_button = QPushButton(tr("scheduler.open"))
        self.scheduler_button.setIcon(QIcon(icon_path("calendar")))
        self.scheduler_button.setIconSize(QSize(scale(16), scale(16)))
        self.scheduler_button.setFixedHeight(scale(36))
        self.scheduler_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.scheduler_button.setProperty("class", "proButtonSecondary")
        self.scheduler_button.clicked.connect(self.open_scheduler_dialog)
        url_layout.addWidget(self.scheduler_button)

        self.schedule_checkbox = QCheckBox(tr("checkbox.schedule"))
        self.schedule_checkbox.setChecked(False)
        self.schedule_checkbox.toggled.connect(self._toggle_schedule_time)
        url_layout.addWidget(self.schedule_checkbox)

        self.schedule_time_input = QDateTimeEdit(QDateTime.currentDateTime().addSecs(300))
        self.schedule_time_input.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.schedule_time_input.setVisible(False)
        url_layout.addWidget(self.schedule_time_input)

        self.completion_action_combo = QComboBox()
        self.completion_action_combo.setFixedHeight(scale(36))
        self.completion_action_combo.setSizePolicy(
            QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
        )
        self.completion_action_combo.setMinimumWidth(scale(180))
        for value, key in (
            ("none", "completion.none"),
            ("exit", "completion.exit"),
            ("sleep", "completion.sleep"),
            ("shutdown", "completion.shutdown"),
        ):
            self.completion_action_combo.addItem(tr(key), value)
        action_index = self.completion_action_combo.findData(self._completion_action)
        self.completion_action_combo.setCurrentIndex(max(0, action_index))
        self.completion_action_combo.setToolTip(tr("completion.action"))
        self.completion_action_combo.currentIndexChanged.connect(self._set_completion_action)
        url_layout.addWidget(self.completion_action_combo)

        root.addWidget(self.url_card)

        self.overview_bar = QFrame()
        self.overview_bar.setObjectName("queueOverview")
        self.overview_bar.setMinimumHeight(scale(58))
        overview_layout = QGridLayout(self.overview_bar)
        overview_layout.setContentsMargins(scale(8), scale(4), scale(8), scale(4))
        overview_layout.setHorizontalSpacing(scale(12))
        overview_layout.setVerticalSpacing(scale(4))
        self._metrics_layout = overview_layout
        self.metric_labels: dict[str, QLabel] = {}
        self._metrics_data = (
            ("active", "metrics.active", "0"),
            ("queued", "metrics.queued", "0"),
            ("complete", "metrics.complete", "0"),
            ("failed", "metrics.failed", "0"),
            ("throughput", "metrics.throughput", "0.0 MB/s"),
        )
        self._metrics_cards: list[QWidget] = []
        for key, caption_key, initial_value in self._metrics_data:
            group = QFrame(self.overview_bar)
            group.setObjectName("overviewMetric")
            group_layout = QVBoxLayout(group)
            group_layout.setContentsMargins(scale(10), scale(4), scale(10), scale(4))
            group_layout.setSpacing(0)
            caption = QLabel(tr(caption_key), group)
            caption.setObjectName("metricCaption")
            value = QLabel(initial_value, group)
            value.setObjectName("metricValue")
            group_layout.addWidget(caption)
            group_layout.addWidget(value)
            self.metric_labels[key] = value
            self._metrics_cards.append(group)
        root.addWidget(self.overview_bar)

        # ========================================================================
        # 3. BAR 2 — QUEUE CONTROLS, CATEGORY DROPDOWN & SEARCH CARD (48px)
        # ========================================================================
        self.action_card = QFrame()
        self.action_card.setObjectName("ActionCard")
        self.action_card.setFixedHeight(scale(48))
        action_layout = QHBoxLayout(self.action_card)
        action_layout.setContentsMargins(scale(12), 0, scale(12), 0)
        action_layout.setSpacing(scale(8))

        # --- Left: Queue Controls ---
        queue_controls = QHBoxLayout()
        queue_controls.setSpacing(scale(6))
        queue_controls.setContentsMargins(0, 0, 0, 0)

        self.start_button = QPushButton(tr("button.start_all"))
        self.start_button.setIcon(QIcon(icon_path("play")))
        self.start_button.setIconSize(QSize(scale(16), scale(16)))
        self.start_button.setFixedHeight(scale(32))
        self.start_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.start_button.setProperty("class", "proButtonPrimary")
        queue_controls.addWidget(self.start_button)

        self.pause_button = QPushButton(tr("button.pause_all"))
        self.pause_button.setIcon(QIcon(icon_path("pause")))
        self.pause_button.setIconSize(QSize(scale(16), scale(16)))
        self.pause_button.setFixedHeight(scale(32))
        self.pause_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.pause_button.setProperty("class", "proButtonSecondary")
        queue_controls.addWidget(self.pause_button)

        self.resume_button = QPushButton(tr("button.resume_all"))
        self.resume_button.setIcon(QIcon(icon_path("play")))
        self.resume_button.setIconSize(QSize(scale(16), scale(16)))
        self.resume_button.setFixedHeight(scale(32))
        self.resume_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.resume_button.setProperty("class", "proButtonSecondary")
        queue_controls.addWidget(self.resume_button)

        self.remove_button = QPushButton(tr("button.remove"))
        self.remove_button.setIcon(QIcon(icon_path("trash")))
        self.remove_button.setIconSize(QSize(scale(16), scale(16)))
        self.remove_button.setFixedHeight(scale(32))
        self.remove_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.remove_button.setProperty("class", "proButtonDanger")
        queue_controls.addWidget(self.remove_button)

        # Divider between the primary transport group and the secondary actions.
        self._toolbar_separator = QFrame()
        self._toolbar_separator.setObjectName("toolbarSeparator")
        self._toolbar_separator.setFrameShape(QFrame.Shape.NoFrame)
        self._toolbar_separator.setFixedWidth(scale(1))
        queue_controls.addWidget(self._toolbar_separator)

        self.import_button = QPushButton(tr("button.import_list"))
        self.import_button.setIcon(QIcon(icon_path("import")))
        self.import_button.setIconSize(QSize(scale(16), scale(16)))
        self.import_button.setFixedHeight(scale(32))
        self.import_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.import_button.setProperty("class", "proButtonSecondary")
        self.import_button.setToolTip(tr("dialog.import_urls"))
        self.import_button.clicked.connect(self.import_urls)
        queue_controls.addWidget(self.import_button)

        # Overflow menu holds the actions that drop out of the main strip as the
        # window narrows: import, resume unfinished, retry failed, and the clear
        # / remove actions. It only appears in the 1500-1800 px band; outside that
        # band the same actions stay reachable through the application menus.
        self.overflow_button = QPushButton()
        self.overflow_button.setObjectName("overflowButton")
        self.overflow_button.setIcon(QIcon(icon_path("chevron-down")))
        self.overflow_button.setIconSize(QSize(scale(14), scale(14)))
        self.overflow_button.setFixedHeight(scale(32))
        self.overflow_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.overflow_button.setProperty("class", "proButtonSecondary")
        self.overflow_button.setToolTip(tr("button.import_list"))
        self.overflow_button.setAccessibleName(tr("button.import_list"))

        self._overflow_menu = QMenu(self)
        self._overflow_menu.addAction(tr("button.import_list"), self.import_urls)
        self._overflow_menu.addAction(
            tr("button.resume_unfinished"), self.resume_unfinished_downloads
        )
        self._overflow_menu.addAction(tr("button.retry_failed"), self.retry_failed)
        self._overflow_menu.addSeparator()
        self._overflow_menu.addAction(tr("button.clear_queue"), self.clear_queue)
        self._overflow_menu.addAction(tr("button.clear_completed"), self.clear_completed)
        self._overflow_menu.addAction(tr("button.remove_failed"), self.remove_failed)
        self.overflow_button.setMenu(self._overflow_menu)
        queue_controls.addWidget(self.overflow_button)

        # Secondary toolbar actions kept as attributes so they can be surfaced by
        # the overflow menu or the application menus at any window size.
        self.resume_incomplete_button = QPushButton(tr("button.resume_unfinished"))
        self.resume_incomplete_button.clicked.connect(self.resume_unfinished_downloads)
        self.retry_button = QPushButton(tr("button.retry_failed"))
        self.retry_button.clicked.connect(self.retry_failed)
        self.clear_button = QPushButton(tr("button.clear_queue"))
        self.clear_button.clicked.connect(self.clear_queue)
        self.clear_completed_button = QPushButton(tr("button.clear_completed"))
        self.clear_completed_button.clicked.connect(self.clear_completed)
        self.remove_failed_button = QPushButton(tr("button.remove_failed"))
        self.remove_failed_button.clicked.connect(self.remove_failed)
        for button in (
            self.resume_incomplete_button,
            self.retry_button,
            self.clear_button,
            self.clear_completed_button,
            self.remove_failed_button,
        ):
            button.setVisible(False)

        action_layout.addLayout(queue_controls)

        # --- Center: Status Filter Tabs + Category Dropdown ---
        center_layout = QHBoxLayout()
        center_layout.setSpacing(scale(8))
        center_layout.setContentsMargins(0, 0, 0, 0)

        self.filter_tabs = QTabBar()
        self.filter_tabs.setObjectName("quickFilters")
        self.filter_tabs.setExpanding(False)
        self.filter_tabs.setUsesScrollButtons(False)
        self.filter_tabs.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.filter_tabs.setDrawBase(False)
        for key in (FILTER_ALL, FILTER_ACTIVE, FILTER_QUEUED, FILTER_COMPLETE, FILTER_FAILED):
            tab_index = self.filter_tabs.addTab(tr(f"filter.{key}"))
            self.filter_tabs.setTabData(tab_index, key)
        self.filter_tabs.setToolTip(tr("filter.tooltip"))
        center_layout.addWidget(self.filter_tabs)

        self.category_combo = QComboBox()
        self.category_combo.setFixedHeight(scale(32))
        self.category_combo.setMinimumWidth(scale(140))
        self.category_combo.setMaximumWidth(scale(220))
        self.category_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for category, label_key in CATEGORY_OPTIONS:
            self.category_combo.addItem(tr(label_key), category)
        self.category_combo.setToolTip(tr("category.filter_tooltip"))
        center_layout.addWidget(self.category_combo)

        action_layout.addLayout(center_layout, 1)

        # --- Right: Search + Sort ---
        right_tools = QHBoxLayout()
        right_tools.setSpacing(scale(8))
        right_tools.setContentsMargins(0, 0, 0, 0)

        self.search_field = QLineEdit()
        self.search_field.setObjectName("searchField")
        self.search_field.setPlaceholderText("Search...")
        self.search_field.setClearButtonEnabled(True)
        self.search_field.setToolTip(tr("search.tooltip"))
        self.search_field.setFixedHeight(scale(32))
        self.search_field.setMinimumWidth(scale(120))
        self.search_field.setMaximumWidth(scale(320))
        self.search_field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        right_tools.addWidget(self.search_field)

        self.sort_combo = QComboBox()
        self.sort_combo.setFixedHeight(scale(32))
        self.sort_combo.setMinimumWidth(scale(120))
        self.sort_combo.setMaximumWidth(scale(200))
        self.sort_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for key in (SORT_PRIORITY, SORT_NAME, SORT_SIZE, SORT_PROGRESS, SORT_DATE):
            self.sort_combo.addItem(tr(f"sort.{key}"), key)
        self.sort_combo.setToolTip(tr("sort.tooltip"))
        right_tools.addWidget(self.sort_combo)

        self.convert_button = QPushButton(tr("details.convert_button"))
        self.convert_button.setObjectName("convertButton")
        self.convert_button.setIcon(QIcon(icon_path("convert")))
        self.convert_button.setIconSize(QSize(scale(16), scale(16)))
        self.convert_button.setFixedHeight(scale(32))
        self.convert_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.convert_button.setProperty("class", "proButtonPrimary")
        self.convert_button.setToolTip(tr("details.convert_button_hint"))
        self.convert_button.setAccessibleDescription(tr("details.convert_button_hint"))
        self.convert_button.clicked.connect(self.open_convert_dialog)
        right_tools.addWidget(self.convert_button)

        # Slides the details panel open on narrow windows where it is collapsed.
        self.details_toggle_button = QPushButton(tr("view.show_details"))
        self.details_toggle_button.setObjectName("detailsToggle")
        self.details_toggle_button.setIcon(QIcon(icon_path("details")))
        self.details_toggle_button.setIconSize(QSize(scale(14), scale(14)))
        self.details_toggle_button.setFixedHeight(scale(32))
        self.details_toggle_button.setSizePolicy(
            QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
        )
        self.details_toggle_button.setProperty("class", "proButtonSecondary")
        self.details_toggle_button.setToolTip(tr("view.show_details"))
        self.details_toggle_button.setAccessibleName(tr("view.show_details"))
        self.details_toggle_button.clicked.connect(self._toggle_narrow_details)
        right_tools.addWidget(self.details_toggle_button)

        action_layout.addLayout(right_tools)

        root.addWidget(self.action_card)

        # ========================================================================
        # 4. MAIN SPLITTER — QUEUE LIST (74%) + DETAILS PANEL (26%)
        # ========================================================================
        self.splitter = QSplitter()
        self.splitter.setObjectName("mainSplitter")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(scale(6))

        # --- Left: Queue Container ---
        self.queue_container = QFrame()
        self.queue_container.setObjectName("QueueCard")
        self.queue_container.setMinimumWidth(scale(320))
        self.queue_container.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        queue_layout = QVBoxLayout(self.queue_container)
        queue_layout.setContentsMargins(0, 0, 0, 0)
        queue_layout.setSpacing(0)

        self.queue_list = QListWidget()
        self.queue_list.setObjectName("queueList")
        self.queue_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.queue_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.queue_list.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        queue_layout.addWidget(self.queue_list)

        # Empty State
        self.queue_empty_widget = QWidget()
        self.queue_empty_widget.setObjectName("queueEmptyState")
        empty_layout = QVBoxLayout(self.queue_empty_widget)
        empty_layout.setContentsMargins(scale(24), scale(24), scale(24), scale(24))
        empty_layout.setSpacing(scale(12))
        empty_layout.addStretch(1)
        self.queue_empty_icon = QLabel()
        self.queue_empty_icon.setObjectName("queueEmptyIcon")
        self.queue_empty_icon.setPixmap(tinted_icon_pixmap("download", 48))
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
        self.queue_empty_action.setIcon(QIcon(icon_path("download")))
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

        # --- Right: Details Panel ---
        self.details_panel = DownloadDetailsPanel()
        self.details_panel.setObjectName("DetailsCard")
        self.details_panel.setMinimumWidth(scale(260))
        self.details_panel.setMaximumWidth(scale(320))
        self.details_panel.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

        self.splitter.addWidget(self.queue_container)
        self.splitter.addWidget(self.details_panel)
        self.splitter.setStretchFactor(0, 74)
        self.splitter.setStretchFactor(1, 26)
        self.splitter.setSizes([scale(1000), scale(280)])

        root.addWidget(self.splitter, 1)

        # ========================================================================
        # 5. STATUS BAR (28px)
        # ========================================================================
        self.status_bar = QStatusBar()
        self.status_bar.setFixedHeight(scale(28))
        self.setStatusBar(self.status_bar)
        self.total_items_label = QLabel("1 download • 0 active • 0 failed")
        self.total_items_label.setObjectName("totalItems")
        self.status_bar.addWidget(self.total_items_label)

        self.metadata_probe_indicator = QProgressBar()
        self.metadata_probe_indicator.setObjectName("metadataProbeIndicator")
        self.metadata_probe_indicator.setRange(0, 0)
        self.metadata_probe_indicator.setTextVisible(False)
        self.metadata_probe_indicator.setFixedSize(scale(64), scale(8))
        self.metadata_probe_indicator.setAccessibleName(tr("confirmation.probing"))
        self.metadata_probe_indicator.hide()
        self.status_bar.addPermanentWidget(self.metadata_probe_indicator)

        self.usage_label = QLabel()
        self.usage_label.setObjectName("usageCounter")
        self.usage_label.setText("Today 0 B · Total 0 B")
        self.status_bar.addPermanentWidget(self.usage_label)

        # ========================================================================
        # SIGNAL CONNECTIONS
        # ========================================================================
        self.add_button.clicked.connect(self.add_url_to_queue)
        self.destination_button.clicked.connect(self.choose_destination)
        self.start_button.clicked.connect(
            lambda _checked=False: self.start_queue(include_scheduled=True)
        )
        self.pause_button.clicked.connect(self.pause_queue)
        self.resume_button.clicked.connect(self.resume_queue)
        self.remove_button.clicked.connect(self.remove_selected)
        self.queue_list.itemSelectionChanged.connect(self._on_queue_selected)
        self.url_field.returnPressed.connect(self.add_url_to_queue)
        self.search_field.textChanged.connect(self._on_search_changed)
        self.filter_tabs.currentChanged.connect(self._apply_queue_filters)
        self.category_combo.currentIndexChanged.connect(self._apply_queue_filters)
        self.sort_combo.currentIndexChanged.connect(self._apply_queue_filters)
        self.queue_list.customContextMenuRequested.connect(self._show_queue_context_menu)

        # Window setup
        self.setMinimumSize(BP_MIN_WIDTH, BP_MIN_HEIGHT)
        self.resize(scale(1280), scale(760))
        self._metrics_columns = 0
        self._metrics_column_rows = 0
        self._adjust_metrics_columns(self.width())
        self.queue_container.setProperty("surface", "QueueCard")
        self.details_panel.setProperty("surface", "DetailsCard")

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self._refresh_running_queue)
        self.refresh_timer.start(400)
        self._details_visible = True
        self._details_animation: QPropertyAnimation | None = None
        self._layout_debounce = QTimer(self)
        self._layout_debounce.setSingleShot(True)
        self._layout_debounce.timeout.connect(self._debounced_layout_update)
        self._search_debounce = QTimer(self)
        self._search_debounce.setSingleShot(True)
        self._search_debounce.timeout.connect(self._apply_queue_filters)
        self._pending_size = (0, 0)

        # Bridge watchdog
        self._bridge_misses = 0
        self._bridge_check_lock = threading.Lock()
        self.bridge_timer = QTimer(self)
        self.bridge_timer.timeout.connect(self._check_bridge_alive)
        self.bridge_timer.start(BRIDGE_WATCHDOG_INTERVAL_MS)

        # Legacy workspace stack (kept for compatibility)
        self.queue_page = central
        self.converter_widget = MediaConverterWidget(self.manager.output_dir)
        self.converter_widget.conversion_succeeded.connect(self._on_local_conversion_succeeded)

        from download_manager.ui.browser_widget import BrowserWidget

        self.browser_widget = BrowserWidget(self)
        self.browser_page = self.browser_widget
        # Backward-compatible aliases used by capture-state refresh / retranslate.
        self.browser_capture_status = self.browser_widget.capture_status_label
        self.auto_capture_checkbox = self.browser_widget.auto_capture_checkbox
        self.clipboard_monitor_checkbox = self.browser_widget.clipboard_monitor_checkbox
        self.browser_guide = self.browser_widget.guide_button
        self.browser_widget.auto_capture_toggled.connect(self._set_auto_capture_enabled)
        self.browser_widget.open_setup_requested.connect(self.open_browser_setup)
        self.browser_widget.guide_requested.connect(self.open_browser_guide)
        self.browser_widget.open_settings_requested.connect(self._open_browser_capture_settings)
        self.browser_widget.set_auto_capture_checked(self._capture_registry.get_capture_state()[0])

        self.workspace_stack = QStackedWidget()
        self.workspace_stack.setObjectName("workspaceStack")
        self.workspace_stack.addWidget(self.queue_page)
        self.workspace_stack.addWidget(self.converter_widget)
        self.workspace_stack.addWidget(self.browser_page)

        from download_manager.ui.settings_widget import SettingsWidget

        self.settings_widget = SettingsWidget(self)
        self.settings_widget.save_requested.connect(self._save_settings)
        self.workspace_stack.addWidget(self.settings_widget)

        self.light_mode_label = QLabel("AURELIA")
        self.light_mode_label.setObjectName("lightModeBadge")
        self.light_mode_label.hide()

        self.top_header.hide()
        self.module_bar = QFrame()
        self.module_bar.setObjectName("moduleBar")
        self.module_bar.setFixedHeight(scale(56))
        top_layout = QHBoxLayout(self.module_bar)
        top_layout.setContentsMargins(scale(18), 0, scale(18), 0)
        top_layout.setSpacing(scale(10))
        top_layout.addWidget(self.header_icon)
        top_layout.addWidget(self.header_title)
        top_layout.addWidget(self.header_version)
        top_layout.addSpacing(scale(16))

        self.downloads_nav_button = QPushButton(tr("navigation.downloads"))
        self.downloads_nav_button.setObjectName("downloadsNavButton")
        self.downloads_nav_button.setCheckable(True)
        self.downloads_nav_button.setChecked(True)
        self.downloads_nav_button.clicked.connect(lambda: self._switch_workspace(0))
        self.downloads_nav_button.setVisible(False)

        self.converter_nav_button = QPushButton(tr("navigation.converter"))
        self.converter_nav_button.setObjectName("converterNavButton")
        self.converter_nav_button.setCheckable(True)
        self.converter_nav_button.clicked.connect(lambda: self._switch_workspace(1))
        self.converter_nav_button.setVisible(False)

        top_layout.addWidget(self.module_tabs, 1, Qt.AlignmentFlag.AlignCenter)
        top_layout.addWidget(self.status_label)
        top_layout.addWidget(self.drop_zone_button)

        workspace = QWidget()
        workspace_layout = QHBoxLayout(workspace)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(0)
        content_column = QWidget()
        content_layout = QVBoxLayout(content_column)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        content_layout.addWidget(self.module_bar)
        content_layout.addWidget(self.workspace_stack, 1)
        self._workspace_layout = workspace_layout
        self._content_column = content_column
        workspace_layout.addWidget(content_column, 1)

        self.setCentralWidget(workspace)

        self._build_menus()
        self._build_shortcuts()

    def _switch_workspace(self, page: int) -> None:
        """Switch workspace page and update module tabs."""
        if page < 0 or page >= self.workspace_stack.count():
            return
        self.workspace_stack.setCurrentIndex(page)
        self.module_tabs.setCurrentIndex(page)
        # Update navigation panel buttons for backward compatibility
        if hasattr(self, "downloads_nav_button"):
            self.downloads_nav_button.setChecked(page == 0)
        if hasattr(self, "converter_nav_button"):
            self.converter_nav_button.setChecked(page == 1)
        if hasattr(self, "browser_nav_button"):
            self.browser_nav_button.setChecked(page == 2)

    def _select_navigation_filter(self, filter_key: str) -> None:
        for index in range(self.filter_tabs.count()):
            if self.filter_tabs.tabData(index) == filter_key:
                self.filter_tabs.setCurrentIndex(index)
                break
        if self.workspace_stack.currentIndex() != 0:
            self._switch_workspace(0)

    def _update_status_navigation(self) -> None:
        if not hasattr(self, "status_filter_buttons"):
            return
        counts = {
            FILTER_ALL: len(self.queue.items),
            FILTER_ACTIVE: sum(item.is_running for item in self.queue.items),
            FILTER_QUEUED: sum(
                not item.is_running and not item.is_complete and not item.error
                for item in self.queue.items
            ),
            FILTER_COMPLETE: sum(item.is_complete for item in self.queue.items),
            FILTER_FAILED: sum(bool(item.error) for item in self.queue.items),
        }
        selected = str(self.filter_tabs.tabData(self.filter_tabs.currentIndex()) or FILTER_ALL)
        for filter_key, button in self.status_filter_buttons:
            label = tr(f"filter.{filter_key}")
            button.setText(
                "" if self.width() < BP_COMPACT_WIDTH else f"{label}  {counts[filter_key]}"
            )
            button.setToolTip(f"{label}: {counts[filter_key]}")
            button.setAccessibleName(button.toolTip())
            button.setChecked(filter_key == selected)

    def _open_browser_capture_settings(self) -> None:
        dialog = SettingsDialog(self)
        dialog.tabs.setCurrentIndex(4)
        dialog.exec()

    def open_browser_setup(self) -> None:
        """Start the local capture bridge and report its state."""
        try:
            start_background_bridge()
        except Exception:  # pragma: no cover - defensive
            logger.debug("Starting capture bridge failed", exc_info=True)
        self._refresh_browser_capture_status()
        self._show_toast(tr("browser.service_running", default="Capture bridge started"))

    def open_browser_guide(self) -> None:
        """Explain how to pin the capture button on supported sites."""
        self._show_toast(
            tr(
                "browser.guide.intro",
                default="Pin Aurelia Download Capture from your browser's extensions menu.",
            ),
            duration_ms=5200,
        )

    def _set_auto_capture_enabled(self, enabled: bool) -> None:
        self._capture_registry.set_capture_enabled(bool(enabled))
        self._refresh_browser_capture_status()

    def _refresh_browser_capture_status(self) -> None:
        enabled, _watermark = self._capture_registry.get_capture_state()
        connected = bridge_is_running(timeout=0.1)
        if hasattr(self, "browser_widget"):
            state = tr("browser.capture_enabled") if enabled else tr("browser.capture_disabled")
            service = tr("status.ready") if connected else tr("status.error")
            self.browser_widget.set_capture_status(f"{state} · {service}", connected)
        else:  # pragma: no cover - defensive
            state = tr("browser.capture_enabled") if enabled else tr("browser.capture_disabled")
            service = tr("status.ready") if connected else tr("status.error")
            self.browser_capture_status.setText(f"{state} · {service}")

    def _select_navigation_category(self, category: str) -> None:
        index = self.category_combo.findData(category)
        if index >= 0:
            self.category_combo.setCurrentIndex(index)
        if self.workspace_stack.currentIndex() != 0:
            self._switch_workspace(0)

    def _save_settings(self) -> None:
        """Persist the rich Settings page values (best-effort, non-fatal)."""
        try:
            self.settings().setValue("settings.saved_at", QDateTime.currentDateTime())
            self.settings().sync()
        except Exception:  # pragma: no cover - defensive
            logger.debug("Saving settings failed", exc_info=True)
        self.status_label.setText("Settings saved")

    def _update_category_navigation(self) -> None:
        if not hasattr(self, "category_nav_buttons"):
            return
        counts = {
            category: (
                len(self.queue.items)
                if not category
                else sum(item.category == category for item in self.queue.items)
            )
            for category, _button in self.category_nav_buttons
        }
        selected = str(self.category_combo.currentData() or "")
        for category, button in self.category_nav_buttons:
            label = tr(dict(CATEGORY_OPTIONS)[category])
            button.setText(
                "" if self.width() < BP_COMPACT_WIDTH else f"{label}  {counts[category]}"
            )
            button.setToolTip(f"{label}: {counts[category]}")
            button.setAccessibleName(button.toolTip())
            button.setChecked(category == selected)

    def _on_local_conversion_succeeded(self, path: str) -> None:
        self.status_label.setText(tr("converter.done", name=Path(path).name))
        self._play_completion_sound()

    def _play_completion_sound(self) -> None:
        if bool(self.database.get_setting("completion_sound_enabled", True)):
            self._completion_sound.play()

    # -----------------------------------------------------------------------
    # Menus and keyboard shortcuts
    # -----------------------------------------------------------------------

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
        self._theme_action.setChecked(True)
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
        # A short viewport (e.g. a 1280x500 window) cannot fit the details card
        # beside the queue without squeezing both, so it collapses like the
        # compact tier regardless of width.
        short_viewport = height < BP_COMPACT_HEIGHT

        # Determine responsive tier
        is_big_screen = width >= BP_BIG_SCREEN
        is_large_desktop = width >= BP_LARGE_DESKTOP and not is_big_screen
        is_standard_laptop = BP_STANDARD_LAPTOP <= width < BP_LARGE_DESKTOP
        is_compact = width < BP_STANDARD_LAPTOP

        show_overview = width >= BP_ICON_ONLY and not very_short
        self.overview_bar.setVisible(show_overview)
        if not show_overview:
            self.overview_bar.setFixedHeight(scale(52))
        self.module_bar.setVisible(not very_short)
        self.module_bar.setFixedHeight(scale(44 if very_short else 56))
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

        self._root_layout.setContentsMargins(body_margin, body_margin, body_margin, body_margin)

        if hasattr(self, "_content_column"):
            if is_big_screen:
                self._content_column.setMaximumWidth(scale(2400))
                self._workspace_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            elif width >= 1680:
                self._content_column.setMaximumWidth(scale(1680))
                self._workspace_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            else:
                self._content_column.setMaximumWidth(16777215)
                self._workspace_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self._root_layout.setSpacing(root_spacing)

        # On laptop-width screens and below, stack the filter bar above the URL
        # entry so neither control is pushed off the right edge of the window.
        wide_order = is_big_screen or is_large_desktop
        url_card, overview_bar, action_card = self.url_card, self.overview_bar, self.action_card
        order = (
            (url_card, overview_bar, action_card)
            if wide_order
            else (action_card, overview_bar, url_card)
        )
        for widget in (url_card, overview_bar, action_card):
            self._root_layout.removeWidget(widget)
        splitter_index = self._root_layout.indexOf(self.splitter)
        for position, widget in enumerate(order):
            self._root_layout.insertWidget(splitter_index + position, widget)

        # Queue container minimum size
        self.queue_container.setMinimumWidth(
            max(scale(160), min(scale(320), width - 2 * body_margin - scale(16)))
        )
        self.queue_container.setMinimumHeight(scale(40 if very_short else 0))

        # Details panel visibility per tier
        details = self.splitter.widget(1) if self.splitter.count() > 1 else None
        if is_big_screen and not short_viewport:
            # Big screen / 4K: DetailsCard at 400px, always visible with extra breathing room
            self._narrow_details_active = False
            self.queue_container.setVisible(True)
            if details is not None:
                details.setVisible(True)
                details.setMaximumWidth(scale(400))
                details.setMinimumWidth(scale(360))
            self._details_visible = True
            self.details_toggle_button.setVisible(False)
        elif is_large_desktop and not short_viewport:
            # Large desktop: DetailsCard at 320px, always visible
            self._narrow_details_active = False
            self.queue_container.setVisible(True)
            if details is not None:
                details.setVisible(True)
                details.setMaximumWidth(scale(320))
                details.setMinimumWidth(scale(300))
            self._details_visible = True
            self.details_toggle_button.setVisible(False)
        elif is_standard_laptop and not short_viewport:
            # Standard laptop: DetailsCard at 270px, always visible
            self._narrow_details_active = False
            self.queue_container.setVisible(True)
            if details is not None:
                details.setVisible(True)
                details.setMaximumWidth(scale(270))
                details.setMinimumWidth(scale(260))
            self._details_visible = True
            self.details_toggle_button.setVisible(False)
        else:  # compact
            # Compact: Collapse DetailsCard, show toggle button
            self.queue_container.setVisible(not self._narrow_details_active)
            if details is not None:
                details.setVisible(self._narrow_details_active)
                details.setMinimumWidth(
                    max(
                        scale(160),
                        min(scale(DETAILS_MIN_WIDTH), width - 2 * body_margin - scale(8)),
                    )
                )
            self._details_visible = False
            self.details_toggle_button.setVisible(True)

        # Toolbar buttons drop out in priority order as the window narrows:
        # import + separator (>= 1800), overflow menu (1500-1800), remove (>= 1500).
        self._toolbar_separator.setVisible(width >= BP_TOOLBAR_SECONDARY)
        self.import_button.setVisible(width >= BP_TOOLBAR_SECONDARY)
        self.overflow_button.setVisible(BP_TOOLBAR_MODIFY <= width < BP_TOOLBAR_SECONDARY)
        self.remove_button.setVisible(width >= BP_TOOLBAR_MODIFY)

        # Compact actions: hide text on very narrow windows (compact tier)
        compact_actions = is_compact
        self.add_button.setText("" if compact_actions else tr("button.queue_url"))
        self.add_button.setToolTip(tr("button.queue_url"))
        if compact_actions:
            self.add_button.setIcon(QIcon(icon_path("download")))
            self.add_button.setProperty("iconic", "true")
            self.add_button.setMinimumWidth(scale(44))
            self.add_button.setMaximumWidth(scale(44))
        else:
            self.add_button.setIcon(QIcon())
            self.add_button.setProperty("iconic", None)
            self.add_button.setMinimumWidth(0)
            self.add_button.setMaximumWidth(16777215)
        self.add_button.style().unpolish(self.add_button)
        self.add_button.style().polish(self.add_button)

        # Queue control buttons - compact mode on compact tier
        for button, label, tooltip in (
            (self.start_button, tr("button.start_all"), tr("button.start_all")),
            (self.pause_button, tr("button.pause_all"), tr("button.pause_all")),
            (self.resume_button, tr("button.resume_all"), tr("button.resume_all")),
            (self.remove_button, tr("button.remove"), tr("button.remove")),
        ):
            button.setText("" if compact_actions else label)
            button.setFixedHeight(scale(38 if compact_actions else 32))
            button.setToolTip(tooltip)
            if compact_actions:
                button.setMinimumWidth(scale(44))
                button.setMaximumWidth(scale(44))
            else:
                button.setMinimumWidth(button.sizeHint().width())
                button.setMaximumWidth(16777215)

        # Search field: Expanding with minimum width, visible on all tiers >= 480
        self.search_field.setVisible(width >= BP_FILTER)
        if not compact_actions:
            self.search_field.setMinimumWidth(scale(120))
            self.search_field.setMaximumWidth(scale(320))
        else:
            self.search_field.setMinimumWidth(scale(100))
            self.search_field.setMaximumWidth(scale(200))

        # Category filter visibility - hidden on compact tier
        self.category_combo.setVisible(width >= BP_CATEGORY_FILTER)

        # Sort combo visibility - hidden on compact tier
        self.sort_combo.setVisible(width >= BP_SORT)

        # Compact toolbar actions stay icon-only with tooltips on compact tier
        for button, label_key in (
            (self.destination_button, "button.choose_folder"),
            (self.scheduler_button, "scheduler.open"),
        ):
            if compact_actions:
                button.setText("")
                button.setMinimumWidth(scale(44))
                button.setMaximumWidth(scale(44))
                button.setToolTip(tr(label_key))
            else:
                button.setText(tr(label_key))
                button.setMinimumWidth(0)
                button.setMaximumWidth(16777215)

        # Completion conversion stays available on wider layouts.
        self.convert_button.setVisible(width >= 900)
        if compact_actions:
            self.convert_button.setText("")
            self.convert_button.setMinimumWidth(scale(44))
            self.convert_button.setMaximumWidth(scale(44))
        else:
            self.convert_button.setText(tr("details.convert_button"))
            self.convert_button.setMinimumWidth(self.convert_button.sizeHint().width())
            self.convert_button.setMaximumWidth(16777215)

        # Destination and scheduler buttons must keep their full labels on non-compact
        if compact_actions:
            for button in (self.destination_button, self.scheduler_button, self.drop_zone_button):
                button.setText("")
                button.setMinimumWidth(scale(44))
                button.setMaximumWidth(scale(44))
        else:
            self.destination_button.setText(tr("button.choose_folder"))
            self.destination_button.setMinimumWidth(self.destination_button.sizeHint().width())
            self.destination_button.setMaximumWidth(16777215)
            self.scheduler_button.setText(tr("scheduler.open"))
            self.scheduler_button.setMinimumWidth(self.scheduler_button.sizeHint().width())
            self.scheduler_button.setMaximumWidth(16777215)
            self.drop_zone_button.setMinimumWidth(self.drop_zone_button.sizeHint().width())
            self.drop_zone_button.setMaximumWidth(16777215)

        # Scheduler and completion action visibility
        schedule_available = width >= BP_SCHEDULE_WIDTH and height >= BP_SCHEDULE_HEIGHT
        if hasattr(self, "schedule_checkbox"):
            self.schedule_checkbox.setVisible(schedule_available)
        if hasattr(self, "schedule_time_input"):
            self.schedule_time_input.setVisible(
                schedule_available and self.schedule_checkbox.isChecked()
            )

        # Clipboard monitor checkbox (now on browser page)
        if hasattr(self, "clipboard_monitor_checkbox"):
            self.clipboard_monitor_checkbox.setVisible(
                width >= BP_CLIPBOARD and height >= BP_CLIPBOARD_HEIGHT
            )

        # Version label visibility
        self.header_version.setVisible(not compact_actions)

        # Drop zone toggle visibility
        self.drop_zone_button.setVisible(width >= BP_ICON_ONLY)

        # Update metrics cards if they exist
        if hasattr(self, "_metrics_cards") and self._metrics_cards:
            self._adjust_metrics_columns(width)

        # Adjust toolbar for width (legacy method for backward compatibility)
        self._adjust_toolbar_for_width(width)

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
        """Wrap the metrics grid to fewer columns on narrower windows."""
        layout = self._metrics_layout
        total_items = len(self._metrics_data)
        if not total_items:
            return

        available = max(scale(200), width - scale(48))
        cols = max(1, min(total_items, available // scale(200)))
        if cols == self._metrics_columns:
            return

        # takeAt() detaches each item; the cards are re-added at the new cell
        # positions below. Only columns this method itself has set are reset:
        # touching an index past the last used column makes QGridLayout grow a
        # phantom trailing column that keeps absorbing a share of the width.
        for i in range(layout.count() - 1, -1, -1):
            layout.takeAt(i)
        for row in range(self._metrics_column_rows + 1):
            layout.setRowStretch(row, 0)
        for col in range(self._metrics_columns):
            layout.setColumnStretch(col, 0)

        for idx, card in enumerate(self._metrics_cards):
            layout.addWidget(card, idx // cols, idx % cols)
        for col in range(cols):
            layout.setColumnStretch(col, 1)

        self._metrics_columns = cols
        self._metrics_column_rows = -(-total_items // cols)
        self.overview_bar.setFixedHeight(scale(52 * self._metrics_column_rows))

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
        queued = sum(
            not item.is_running and not item.is_complete and not item.is_paused
            for item in self.queue.items
        )
        complete = sum(item.is_complete for item in self.queue.items)
        failed = sum(bool(item.error) for item in self.queue.items)
        throughput = sum(max(0.0, item.speed) for item in self.queue.items if item.is_running)
        today_bytes, _all_time_bytes = self._usage_store.totals()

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

        # Legacy compatibility: update metrics labels if they exist
        if hasattr(self, "metric_labels"):
            values = {
                "active": str(active),
                "queued": str(queued),
                "complete": str(complete),
                "failed": str(failed),
                "throughput": f"{throughput / 1_000_000:.1f} MB/s",
                "today": format_bytes(today_bytes),
            }
            for key, value in values.items():
                label = self.metric_labels.get(key)
                if label is not None:
                    label.setText(value)

        if hasattr(self, "telemetry_labels"):
            self.telemetry_labels["speed"].setText(format_speed(throughput))
            self.telemetry_labels["active"].setText(str(active))

        self._update_category_navigation()
        self._update_status_navigation()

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
            popup = DownloadPopup(self)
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
        x = int(self.database.get_setting("drop_zone_x", -1))
        y = int(self.database.get_setting("drop_zone_y", -1))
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

        banner = getattr(self, "_interrupted_banner", None)
        if banner is None:
            banner = QFrame()
            banner.setObjectName("interruptedDownloadBanner")
            layout = QHBoxLayout(banner)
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
            banner._label = label
            banner._resume_button = resume_button
            banner._dismiss_button = dismiss_button
            self._interrupted_banner = banner
            self._root_layout.insertWidget(1, banner)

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
            file_size = int(record.get("file_size") or 0)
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
        self._drain_one(status)
        popup.refresh()

    def _drain_one(self, status: DownloadStatus) -> None:
        """Run a single item in the background.

        The panel's Start is an explicit request, so it runs only the item that
        was clicked and ignores the auto-start bookkeeping entirely.
        """
        if self._runner_thread is not None and self._runner_thread.is_alive():
            # A batch is already in flight. It will not pick this item up, so the
            # panel is told the truth rather than appearing to have done nothing.
            if self._download_popup is not None:
                self._download_popup.show_message(tr("popup.busy"))
            return
        self._runner_thread = threading.Thread(
            target=self.queue.start_item, args=(self.manager, status), daemon=True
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
            self,
        )
        if dialog.exec() == dialog.DialogCode.Accepted:
            enabled, start_time, stop_time, action = dialog.values()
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
        dialog = PlaylistDialog(url, self, entries=entries)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        quality = dialog.selected_quality()
        playlist_title = sanitize_filename(dialog.playlist_title())
        is_audio = str(quality).startswith("mp3")
        convert_profile = "mp3" if is_audio else ""
        if not is_audio:
            convert_quality = ""
        elif str(quality) == "mp3_320":
            convert_quality = "320k"
        else:
            convert_quality = "192k"
        media_format = ""
        if quality == "1080p":
            media_format = "bv*[height<=1080]+ba/b"
        elif quality == "720p":
            media_format = "bv*[height<=720]+ba/b"
        elif quality == "480p":
            media_format = "bv*[height<=480]+ba/b"
        category = "Music" if convert_profile else "Video"
        for entry in dialog.selected_entries():
            entry_url = str(entry.get("webpage_url") or entry.get("url") or "")
            if not entry_url:
                continue
            if not urlsplit(entry_url).scheme and DownloadManager._is_youtube_url(url):
                video_id = str(entry.get("id") or entry_url)
                entry_url = f"https://www.youtube.com/watch?{urlencode({'v': video_id})}"
            entry_title = sanitize_filename(str(entry.get("title") or "Video"))
            destination = str(
                Path(self.manager.output_dir)
                / "Aurelia Download Manager"
                / category
                / playlist_title
                / f"{entry_title}{'.mp3' if convert_profile else ''}"
            )
            self._queue_url(
                entry_url,
                scheduled_at,
                media_format,
                convert_profile,
                convert_quality,
                destination=destination,
                category=category,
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
            self._play_completion_sound()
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
        """Take over any capture the browser handed over, and show the panel.

        The bridge is a separate process so capture survives the window closing.
        While the window *is* open it owns the queue instead, and this is where a
        link the browser sent becomes an item the user can see, pause and cancel.
        """
        touch_heartbeat()
        try:
            captures = drain_captures()
        except OSError:
            return
        if not captures:
            return
        latest: DownloadStatus | None = None
        for capture in captures:
            try:
                capture_url = validate_url(capture.url)
            except ValueError as exc:
                self.status_label.setText(str(exc))
                continue
            if capture.browser_download_id or capture.start_time or capture.state:
                claimed, _fingerprint = self._capture_registry.claim_event(
                    capture_url,
                    browser_download_id=capture.browser_download_id,
                    start_time=capture.start_time,
                    state=capture.state,
                )
                if not claimed:
                    continue
            proceed, duplicate_destination, allow_duplicate = self._duplicate_preflight(
                capture_url,
                filename_from_url(capture_url),
                0,
                "Music" if capture.convert_profile == "mp3" else category_for_url(capture_url),
            )
            if not proceed:
                continue
            if (
                self.queue.duplicate_detection
                and not allow_duplicate
                and self.queue.has_url(
                    capture_url,
                    media_format=capture.media_format,
                    convert_profile=capture.convert_profile,
                    convert_quality=capture.convert_quality,
                )
            ):
                continue
            if (
                self.queue.duplicate_detection
                and not allow_duplicate
                and self.queue.has_existing_file(capture_url, self.manager.output_dir)
            ):
                continue
            try:
                status = self.queue.add_url(
                    capture_url,
                    destination=duplicate_destination,
                    media_format=capture.media_format,
                    convert_profile=capture.convert_profile,
                    convert_quality=capture.convert_quality,
                    auto_start=self._auto_start_downloads(),
                    metadata=(
                        {"request_headers": capture.request_headers}
                        if capture.request_headers
                        else {}
                    ),
                    allow_duplicate=allow_duplicate,
                )
            except ValueError as exc:
                self.status_label.setText(str(exc))
                continue
            latest = status
        if latest is None:
            return
        self.status_label.setText(tr("status.url_queued"))
        self._render_queue()
        # The panel follows the most recent capture, which is the one the user
        # just clicked in the browser.
        self._show_download_popup(latest)
        self._start_auto_items()

    def _on_queue_selected(self) -> None:
        row = self.queue_list.currentRow()
        visible = self._visible_items()
        if 0 <= row < len(visible):
            self._selected_status = visible[row]
            self.details_panel.set_status(visible[row])
        else:
            self.details_panel.set_status(None)
        self._refresh_convert_button(visible[row] if 0 <= row < len(visible) else None)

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
        dialog.conversion_succeeded.connect(lambda _path: self._play_completion_sound())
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
        self.queue.resume_item(status)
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

    def _on_clipboard_changed(self) -> None:
        if not self._clipboard_monitor_enabled:
            return
        clipboard = QApplication.clipboard()
        text = clipboard.text()
        if not text or len(text) > 64 * 1024:
            return

        scheduled_at = self._scheduled_start_time()
        auto_start = self._auto_start_downloads()
        queued = 0
        seen: set[str] = set()
        for line in text.splitlines():
            candidate = line.strip()
            if not candidate or len(candidate) > 8192 or candidate in seen:
                continue
            try:
                validate_url(candidate)
            except ValueError:
                continue
            seen.add(candidate)
            if self.queue.duplicate_detection and self.queue.has_url(
                candidate,
                media_format="",
                convert_profile="",
                convert_quality="",
            ):
                continue
            if self.queue.duplicate_detection and self.queue.has_existing_file(
                candidate, self.manager.output_dir
            ):
                continue
            try:
                self.queue.add_url(candidate, scheduled_at=scheduled_at, auto_start=auto_start)
            except ValueError:
                continue
            queued += 1
            if queued >= 50:
                break

        if queued:
            self.status_bar.showMessage(f"QUEUED {queued} CLIPBOARD URL(S)")
            self._render_queue()
            self._start_auto_items()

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
        if self._metadata_worker is not None:
            self.status_label.setText(tr("confirmation.probing"))
            return
        self._pending_confirmation = {
            "url": url,
            "scheduled_at": scheduled_at,
            "media_format": "",
            "convert_profile": "",
            "convert_quality": "",
        }
        worker = _DownloadMetadataWorker(self.manager, url)
        self._metadata_worker = worker
        self._active_workers.append(worker)
        worker.finished.connect(lambda w=worker: self._discard_active_worker(w))
        worker.probed.connect(self._on_download_metadata_probed)
        worker.failed.connect(self._on_download_metadata_probe_failed)
        worker.finished.connect(self._clear_download_metadata_worker)
        self.status_label.setText(tr("confirmation.probing"))
        self.metadata_probe_indicator.show()
        worker.start()

    def _fallback_download_metadata(self, url: str, probe_error: str = "") -> dict[str, object]:
        return {
            "filename": filename_from_url(url),
            "size": 0,
            "content_type": "application/octet-stream",
            "resume_supported": None,
            "source_domain": urlsplit(url).hostname or "",
            "probe_error": probe_error,
        }

    def _on_download_metadata_probed(self, metadata: dict) -> None:
        assets = metadata.get("assets")
        if isinstance(assets, list) and len(assets) > 1 and self._pending_confirmation:
            self._open_page_grabber(metadata, assets)
            return
        self._show_pending_confirmation(metadata)

    def _open_page_grabber(self, metadata: dict, assets: list) -> None:
        """Let the user pick which of several page assets to download."""
        pending = self._pending_confirmation or {}
        scheduled_at = float(pending.get("scheduled_at", 0.0))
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
            float(pending["scheduled_at"]),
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
        filename = sanitize_filename(str(metadata.get("filename") or filename_from_url(url)))
        category = str(metadata.get("category") or category_for_url(filename))
        show_audio_quality = convert_profile == "mp3" or category in {"Audio", "Music"}
        if show_audio_quality:
            category = "Music"
            filename = sanitize_filename(f"{Path(filename).stem}.mp3")
            convert_profile = "mp3"
            if convert_quality not in {"128k", "192k", "320k"}:
                convert_quality = "192k"
        extension = Path(filename).suffix.lower()
        remembered_paths = self.config_manager.get("download.remembered_paths", {})
        remembered_directory = (
            remembered_paths.get(extension) if isinstance(remembered_paths, dict) else None
        )
        directory = Path(str(remembered_directory)).expanduser() if remembered_directory else None
        if directory is None or not directory.is_dir():
            directory = Path(self.manager.output_dir)
        metadata_size = metadata.get("size")
        total_size = int(metadata_size) if isinstance(metadata_size, int | float) else 0
        allow_duplicate = False
        proceed, renamed_destination, allow_duplicate = self._duplicate_preflight(
            url,
            filename,
            total_size,
            category,
        )
        if not proceed:
            return
        if allow_duplicate:
            renamed_path = Path(renamed_destination)
            filename = renamed_path.name
            directory = renamed_path.parent
        dialog = DownloadConfirmationDialog(
            url=url,
            filename=filename,
            total_size=total_size,
            content_type=str(metadata.get("content_type") or "application/octet-stream"),
            resume_supported=metadata.get("resume_supported")
            if isinstance(metadata.get("resume_supported"), bool)
            else None,
            directory=directory,
            category=category,
            category_options=CATEGORY_OPTIONS[1:],
            probe_error=str(metadata.get("probe_error") or ""),
            size_is_approximate=bool(metadata.get("size_is_approximate")),
            show_audio_quality=show_audio_quality,
            audio_quality=convert_quality or "192k",
            category_destination=remembered_directory is None and not allow_duplicate,
            parent=self,
        )

        central = self.centralWidget()
        if central is not None:
            effect = QGraphicsBlurEffect()
            effect.setBlurRadius(0)
            self._confirmation_blur_effect = effect
            central.setGraphicsEffect(effect)
            self._confirmation_blur_animation = QPropertyAnimation(effect, b"blurRadius", self)
            self._confirmation_blur_animation.setDuration(160)
            self._confirmation_blur_animation.setStartValue(0.0)
            self._confirmation_blur_animation.setEndValue(float(scale(7)))
            self._confirmation_blur_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._confirmation_blur_animation.start()
        try:
            accepted = dialog.exec() == DownloadConfirmationDialog.DialogCode.Accepted
        finally:
            if self._confirmation_blur_animation is not None:
                self._confirmation_blur_animation.stop()
                self._confirmation_blur_animation = None
            if central is not None:
                central.setGraphicsEffect(None)
            self._confirmation_blur_effect = None
        if not accepted:
            return

        selected_extension = Path(dialog.filename).suffix.lower() or extension
        if dialog.remember_path and selected_extension:
            paths = self.config_manager.get("download.remembered_paths", {})
            remembered = dict(paths) if isinstance(paths, dict) else {}
            remembered[selected_extension] = str(
                Path(dialog.directory_edit.text()).expanduser().resolve()
            )
            self.config_manager.set("download.remembered_paths", remembered)
            try:
                self.config_manager.save()
            except OSError as exc:
                logger.warning("Could not save remembered download location: %s", exc)

        start_now = dialog.action == "now"
        selected_schedule = 0.0 if start_now else scheduled_at
        confirmed_metadata = dict(metadata)
        confirmed_metadata["filename"] = dialog.filename
        if dialog.category == "Music":
            convert_profile = "mp3"
            convert_quality = dialog.audio_quality
        if (
            Path(dialog.directory_edit.text()).expanduser().resolve()
            == Path(self.manager.output_dir).expanduser().resolve()
        ):
            queue_destination = str(
                category_directory(dialog.directory_edit.text(), dialog.category)
            )
        else:
            queue_destination = dialog.destination
        self._queue_url(
            url,
            selected_schedule,
            media_format,
            convert_profile,
            convert_quality,
            destination=queue_destination,
            category=dialog.category,
            auto_start=start_now,
            metadata=confirmed_metadata,
            duplicate_checked=True,
            allow_duplicate=allow_duplicate,
        )

    def _probe_then_queue(self, url: str, scheduled_at: float) -> None:
        """Probe *url* for renditions, then ask which one to fetch."""
        self._probe_request_id = time.time_ns()
        request_id = self._probe_request_id
        worker = _FormatProbeWorker(self.manager, url, request_id)
        self._probe_workers[request_id] = worker
        self._active_workers.append(worker)
        worker.finished.connect(lambda w=worker: self._discard_active_worker(w))
        self._probe_worker = worker
        self._probe_url = url
        self._probe_scheduled_at = scheduled_at
        self._probe_dismissed = False

        self._close_probing_dialog()
        self._probing_dialog = FormatProbingDialog(self)
        self._probing_dialog.cancelled.connect(self._on_probe_dismissed)
        self._probing_dialog.show()
        self.status_label.setText(tr("format.probing"))

        worker.probed.connect(self._on_formats_probed)
        worker.failed.connect(self._on_formats_failed)
        worker.finished.connect(self._clear_probing_ui)
        worker.start()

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
        if worker.request_id == self._probe_request_id:
            self._probe_worker = None
            self._close_probing_dialog()

    def _media_download_metadata(
        self,
        url: str,
        result: dict,
        formats: list[dict[str, object]],
        selector: str,
        convert_profile: str,
    ) -> dict[str, object]:
        choice = next(
            (entry for entry in formats if str(entry.get("selector") or "") == selector), None
        )
        if choice is None:
            choice = next(
                (
                    entry
                    for entry in formats
                    if bool(entry.get("compatible")) and bool(entry.get("has_video"))
                ),
                formats[0] if formats else {},
            )
        extension = str(choice.get("ext") or "mp4")
        title = str(result.get("title") or Path(filename_from_url(url)).stem)
        filename = sanitize_filename(f"{Path(title).stem}.{extension}")
        size = choice.get("filesize")
        content_type = (
            "audio/mpeg"
            if extension == "mp3"
            else f"video/{extension}"
            if bool(choice.get("has_video"))
            else f"audio/{extension}"
        )
        return {
            "filename": filename,
            "size": int(size) if isinstance(size, (int, float)) else 0,
            "size_is_approximate": bool(choice.get("size_is_approximate")),
            "content_type": content_type,
            "resume_supported": None,
            "source_domain": urlsplit(url).hostname or "",
            "probe_error": "",
        }

    def _on_formats_probed(self, url: str, request_id: int, result: dict) -> None:
        if request_id != self._probe_request_id or url != self._probe_url:
            return
        formats = list(result.get("formats") or [])  # type: ignore[arg-type]
        title = str(result.get("title") or tr("format.title"))

        if self._probe_dismissed:
            metadata = self._media_download_metadata(url, result, formats, "", "")
            self._show_download_confirmation(url, self._probe_scheduled_at, metadata, "", "", "")
            return
        if not formats:
            metadata = self._media_download_metadata(url, result, formats, "", "")
            self._show_download_confirmation(url, self._probe_scheduled_at, metadata, "", "", "")
            return

        has_video = any(
            bool(choice.get("has_video")) for choice in formats if isinstance(choice, dict)
        )
        dialog = FormatPickerDialog(title, formats, self, has_video=has_video)
        if dialog.exec() == FormatPickerDialog.DialogCode.Accepted:
            media_format = dialog.selected_selector()
            convert_profile = dialog.selected_target()
            convert_quality = dialog.selected_quality()
            metadata = self._media_download_metadata(
                url, result, formats, media_format, convert_profile
            )
            self._show_download_confirmation(
                url,
                self._probe_scheduled_at,
                metadata,
                media_format,
                convert_profile,
                convert_quality,
            )
        else:
            # Cancelling means "not now", so nothing is queued.
            self.status_label.setText(tr("format.cancelled"))

    def _on_formats_failed(self, url: str, request_id: int, error: str) -> None:
        """Probing failed. Fall back to the default rendition rather than
        refusing the download: the link may still work."""
        if request_id != self._probe_request_id or url != self._probe_url:
            return
        if self._probe_dismissed:
            metadata = self._fallback_download_metadata(url, error)
            metadata["filename"] = sanitize_filename(f"{Path(filename_from_url(url)).stem}.mp4")
            metadata["content_type"] = "video/mp4"
            self._show_download_confirmation(url, self._probe_scheduled_at, metadata, "", "", "")
            return
        self.status_label.setText(tr("format.probe_failed", error=error))
        metadata = self._fallback_download_metadata(url, error)
        metadata["filename"] = sanitize_filename(f"{Path(filename_from_url(url)).stem}.mp4")
        metadata["content_type"] = "video/mp4"
        self._show_download_confirmation(url, self._probe_scheduled_at, metadata, "", "", "")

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
        for url in dialog.urls():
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
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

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
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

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
                            lambda _checked=False, item=status, key=profile_key: (
                                self._start_context_conversion(item, key)
                            ),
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
        self._play_completion_sound()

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
            self.status_label.setText(tr("status.queue_running"))
            return
        self.status_label.setText(tr("status.engine_active"))
        self.status_label.setProperty("state", "processing")
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)
        self._runner_thread = threading.Thread(
            target=self._run_queue, args=(include_scheduled,), daemon=True
        )
        self._runner_thread.start()

    def _run_queue(self, include_scheduled: bool = False) -> None:
        self.queue.start_all(self.manager, include_scheduled=include_scheduled)
        self._drain_auto_start()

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
        """Run whatever was queued with an automatic-start request.

        Called right after a URL lands, which is what lets a browser capture or a
        dragged link begin transferring with no second click.
        """
        if not self._auto_start_downloads() or not self.queue.auto_start_items():
            return
        if self._runner_thread is not None and self._runner_thread.is_alive():
            # A batch is already in flight; it drains these when it finishes, so
            # starting a second engine here would double-run the same items.
            return
        self._runner_thread = threading.Thread(target=self._drain_auto_start, daemon=True)
        self._runner_thread.start()

    def _drain_auto_start(self) -> None:
        """Run auto-start items, including any that arrive mid-batch."""
        while (
            not self._shutting_down
            and self._auto_start_downloads()
            and self.queue.auto_start_items()
        ):
            self.queue.start_auto(self.manager)

    def open_settings(self) -> None:
        dialog = SettingsDialog(self)
        if dialog.exec() == dialog.DialogCode.Accepted:
            self._apply_settings()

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
        self.manager.workers = min(32, max(1, int(download_config.get("workers", 16))))
        self.manager.chunk_size = max(64 * 1024, int(download_config.get("chunk_size", 262144)))
        self.destination_label.setText(Path(self.manager.output_dir).name)
        self.destination_label.setToolTip(self.manager.output_dir)

        theme = "light"
        resolved_theme = set_theme(theme)
        self.settings.setValue("appearance/theme", theme)
        self.setStyleSheet(build_stylesheet())
        self.converter_widget.apply_theme()
        self._refresh_telemetry_icons()
        was_blocked = self._theme_action.blockSignals(True)
        self._theme_action.setChecked(resolved_theme == "light")
        self._theme_action.blockSignals(was_blocked)

        language = config.get("appearance", {}).get("language", "en")
        if language != self.settings.value("appearance/language", "en"):
            self.settings.setValue("appearance/language", language)
            from download_manager.i18n import set_language

            set_language(language)
            self._retranslate_ui()

        self.manager.set_max_download_speed(0)

    def _set_light_mode(self, enabled: bool) -> None:
        """Keep the quick theme action and persisted setting in light mode."""
        theme = "light"
        set_theme(theme)
        self.setStyleSheet(build_stylesheet())
        self.converter_widget.apply_theme()
        self._refresh_telemetry_icons()
        was_blocked = self._theme_action.blockSignals(True)
        self._theme_action.setChecked(True)
        self._theme_action.blockSignals(was_blocked)
        appearance = self.config_manager.get_section("appearance")
        appearance["theme"] = theme
        self.config_manager.update_section("appearance", appearance)
        self.config_manager.save()
        self.settings.setValue("appearance/theme", theme)

    def _refresh_telemetry_icons(self) -> None:
        # New layout doesn't use telemetry icons in header
        pass

    def _retranslate_ui(self) -> None:
        self.setWindowTitle(f"{tr('app.name')}  v{__version__}")
        self.header_title.setText(tr("app.title"))
        self.header_version.setText(f"v{__version__}")

        # Update module tabs
        for i in range(self.module_tabs.count()):
            tab_widget = self.module_tabs.tabButton(i, QTabBar.ButtonPosition.LeftSide)
            if tab_widget:
                text_label = tab_widget.findChild(QLabel)
                if text_label:
                    # Map index to translation key
                    keys = [
                        "navigation.downloads",
                        "navigation.converter",
                        "browser.module",
                        "settings.title",
                    ]
                    if i < len(keys):
                        text_label.setText(tr(keys[i]))

        self.converter_widget.retranslate()

        # Legacy navigation buttons
        if hasattr(self, "downloads_nav_button"):
            compact_nav = self.width() < BP_COMPACT_WIDTH
            self.downloads_nav_button.setText("" if compact_nav else tr("navigation.downloads"))
            self.downloads_nav_button.setToolTip(tr("navigation.downloads"))
            self.downloads_nav_button.setAccessibleName(tr("navigation.downloads"))
        if hasattr(self, "converter_nav_button"):
            compact_nav = self.width() < BP_COMPACT_WIDTH
            self.converter_nav_button.setText("" if compact_nav else tr("navigation.converter"))
            self.converter_nav_button.setToolTip(tr("navigation.converter"))
            self.converter_nav_button.setAccessibleName(tr("navigation.converter"))

        if hasattr(self, "_theme_action"):
            self._theme_action.setText(tr("theme.light_mode"))
            self._theme_action.setToolTip(tr("theme.toggle_tooltip"))

        # Update tooltips for new layout buttons
        self.url_field.setPlaceholderText(tr("input.url_placeholder"))
        self.add_button.setToolTip(tr("button.queue_url"))
        self.destination_button.setToolTip(tr("button.choose_folder"))
        self.start_button.setToolTip(tr("button.start_all"))
        self.pause_button.setToolTip(tr("button.pause_all"))
        self.resume_button.setToolTip(tr("button.resume_all"))
        self.remove_button.setToolTip(tr("button.remove"))
        self.convert_button.setToolTip(tr("details.convert_button_hint"))
        if hasattr(self, "schedule_checkbox"):
            self.schedule_checkbox.setToolTip(tr("checkbox.schedule_tooltip"))
        if hasattr(self, "clipboard_monitor_checkbox"):
            self.clipboard_monitor_checkbox.setToolTip(tr("checkbox.clipboard_tooltip"))
        if hasattr(self, "_metrics_heading"):
            self._metrics_heading.setText(tr("metrics.heading"))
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
        from download_manager import updater

        task = updater.UpdateCheckerTask()
        self._update_tasks.add(task)

        def checked(info: updater.UpdateInfo) -> None:
            self._update_tasks.discard(task)
            app_newer = bool(
                info.app_version and updater.compare_versions(info.app_version, __version__) > 0
            )
            local_extractor = updater.installed_extractor_version() or str(
                self.database.get_setting("extractor_version", "0.0.0")
            )
            extractor_newer = bool(
                info.extractor_version
                and updater.compare_versions(info.extractor_version, local_extractor) > 0
            )
            if not app_newer and not extractor_newer:
                QMessageBox.information(
                    self,
                    tr("update.uptodate_title"),
                    tr("update.uptodate_message"),
                )
                return

            message = info.release_notes or ""
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Information)
            box.setWindowTitle(tr("update.available_title"))
            box.setText(message or tr("update.available_message", version=info.app_version))
            if app_newer:
                box.addButton(tr("updates.download_install"), QMessageBox.ButtonRole.AcceptRole)
            if extractor_newer:
                box.addButton(tr("updates.update_extractor"), QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Close)
            box.exec()
            clicked_button = box.clickedButton()
            if clicked_button is not None:
                clicked_text = clicked_button.text()
                if app_newer and clicked_text == tr("updates.download_install"):
                    self._download_and_install_app(info.app_url)
                elif extractor_newer and clicked_text == tr("updates.update_extractor"):
                    self._update_extractor(info)

        def failed(error: str) -> None:
            self._update_tasks.discard(task)
            logger.warning("Update check failed: %s", error)
            QMessageBox.information(
                self,
                tr("update.uptodate_title"),
                tr("updates.error", error=error),
            )

        task.signals.checked.connect(checked)
        task.signals.failed.connect(failed)
        QThreadPool.globalInstance().start(task)

    def _start_update_action(
        self,
        action: Callable[[], object],
        on_success: Callable[[object], object],
    ) -> None:
        from download_manager.updater import UpdateActionTask

        task = UpdateActionTask(action)
        self._update_tasks.add(task)

        def completed(result: object) -> None:
            self._update_tasks.discard(task)
            on_success(result)

        def failed(error: str) -> None:
            self._update_tasks.discard(task)
            logger.warning("Update action failed: %s", error)
            QMessageBox.warning(self, tr("update.available_title"), error)

        task.signals.completed.connect(completed)
        task.signals.failed.connect(failed)
        QThreadPool.globalInstance().start(task)

    def _download_and_install_app(self, update_url: str) -> None:
        from download_manager import updater

        if not update_url:
            QMessageBox.warning(
                self,
                tr("update.available_title"),
                tr("updates.error", error="Missing installer URL"),
            )
            return

        def install() -> str:
            installer = updater.download_app_installer(self.manager, update_url)
            updater.launch_installer(installer)
            return installer

        self._start_update_action(
            install,
            lambda _installer: QMessageBox.information(
                self, tr("update.available_title"), tr("updates.restart_required")
            ),
        )

    def _update_extractor(self, info: object) -> None:
        from download_manager import updater

        url = getattr(info, "extractor_url", "")
        version = getattr(info, "extractor_version", "")

        if not url:
            QMessageBox.warning(
                self,
                tr("update.available_title"),
                tr("updates.error", error="Missing extractor update URL"),
            )
            return

        def install() -> object:
            return updater.install_extractor_update(url, version)

        def installed(_directory: object) -> None:
            self.database.set_setting("extractor_version", version)
            QMessageBox.information(
                self, tr("update.available_title"), tr("updates.extractor_updated")
            )

        self._start_update_action(install, installed)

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
    return args.minimized


def launch_app() -> None:
    from download_manager.updater import prioritize_extractor_plugins

    prioritize_extractor_plugins()
    start_minimized = _start_in_tray()
    os.environ.setdefault("QT_LOGGING_RULES", "qt.gui.fonts=false")
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    instance_guard = SingleInstanceGuard(parent=app)
    if not instance_guard.acquire():
        return
    from download_manager.resources import bundled_font_paths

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

    # --- Application stylesheet: Deep Midnight Navy + 3uTools Azure Blue ---
    # Resolved through resources.resource_path() so it survives PyInstaller
    # freezing (sys._MEIPASS) as well as source-tree runs.  The QSS string is
    # applied to the QApplication before any window is shown, and an empty or
    # missing result is logged loudly instead of failing silently.
    from download_manager.resources import resource_path

    _qss_path = resource_path("download_manager", "ui", "styles.qss")
    try:
        _application_stylesheet = _qss_path.read_text(encoding="utf-8")
    except OSError as _exc:
        logger.error(
            "Failed to load styles.qss from %s: %s; the application will run unstyled",
            _qss_path,
            _exc,
        )
        _application_stylesheet = ""
    if not _application_stylesheet.strip():
        logger.error(
            "styles.qss at %s is empty or missing; Aurelia will fall back to "
            "unstyled gray Qt widgets in the frozen .exe",
            _qss_path,
        )
    app.setStyleSheet(_application_stylesheet)

    app_icon = QIcon(str(asset_path("download-manager.svg")))
    app.setWindowIcon(app_icon)

    setup_config = ConfigManager()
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
                window.show_pending_first_run_tour()
                if (shiboken6.isValid(window) if shiboken6 else True)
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
