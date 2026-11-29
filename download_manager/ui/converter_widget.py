from __future__ import annotations

import os
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QDragEnterEvent, QDropEvent, QFont, QResizeEvent
from PySide6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from download_manager.categories import category_directory
from download_manager.converter import ConversionProfile, MediaConverter
from download_manager.i18n import tr
from download_manager.ui.theme import (
    CARD_SURFACE,
    COBALT_BLUE,
    DEEP_BLUE,
    EMERALD_GREEN,
    INPUT_SURFACE,
    LIGHT_ACCENT,
    LIGHT_BORDER,
    SLATE_800,
    SUNKEN_SURFACE,
    TEXT_BRIGHT,
    TEXT_MUTED_DARK,
    Theme,
    current_theme,
    scale,
)
from download_manager.universal_converter import (
    ALL_FORMATS,
    detect_category,
)

#: Output category folder used for each conversion class.
CATEGORY_FOLDERS = {
    "Audio": "Music",
    "Video": "Video",
    "Image": "Images",
}

#: Per-category target-format catalogs shown in the "Target format" combo.
#: Each entry is (display label, file extension). Categories are strictly
#: separated — Audio never lists video/image items and vice-versa.
AUDIO_CATALOG: tuple[tuple[str, str], ...] = (
    ("MP3 (.mp3) — Universal Audio (Woofer & Car Radio Ready)", ".mp3"),
    ("WAV (.wav) — Uncompressed Lossless PCM", ".wav"),
    ("AAC (.aac) — Advanced Audio Coding", ".aac"),
    ("M4A (.m4a) — Apple / Mobile AAC Audio", ".m4a"),
    ("FLAC (.flac) — Free Lossless Audio", ".flac"),
    ("OGG (.ogg) — Ogg Vorbis Audio", ".ogg"),
    ("OPUS (.opus) — High-Efficiency Modern Audio", ".opus"),
    ("WMA (.wma) — Windows Media Audio", ".wma"),
    ("AMR (.amr) — Mobile Voice / Classic Phone Audio", ".amr"),
    ("AIFF (.aiff) — Apple Studio Lossless Audio", ".aiff"),
    ("AC3 (.ac3) — Dolby Digital Surround Audio", ".ac3"),
    ("DTS (.dts) — Digital Theater Audio", ".dts"),
    ("MP2 (.mp2) — MPEG-1 Layer II Broadcast Audio", ".mp2"),
    ("MKA (.mka) — Matroska Audio Container", ".mka"),
    ("ALAC (.m4a) — Apple Lossless Audio Codec", ".m4a"),
)

VIDEO_CATALOG: tuple[tuple[str, str], ...] = (
    ("MP4 (.mp4) — Universal H.264 + AAC (FastStart)", ".mp4"),
    ("MKV (.mkv) — Matroska High-Definition Video", ".mkv"),
    ("3GP (.3gp) — Classic Mobile Phone Video (H.263 / MPEG-4 + AAC)", ".3gp"),
    ("3G2 (.3g2) — 3GPP2 Mobile Video", ".3g2"),
    ("AVI (.avi) — Classic TV / DVD Player Video (Xvid + MP3)", ".avi"),
    ("MOV (.mov) — Apple QuickTime Video", ".mov"),
    ("WMV (.wmv) — Windows Media Video", ".wmv"),
    ("FLV (.flv) — Flash Video Stream", ".flv"),
    ("WEBM (.webm) — Web VP9 + Opus Video", ".webm"),
    ("MPEG (.mpeg) — MPEG-1 / MPEG-2 Standard Video", ".mpeg"),
    ("MPG (.mpg) — Classic DVD / VCD MPEG Video", ".mpg"),
    ("VOB (.vob) — DVD Video Object", ".vob"),
    ("TS (.ts) — MPEG Transport Stream", ".ts"),
    ("M2TS (.m2ts) — Blu-ray HD Transport Stream", ".m2ts"),
    ("M4V (.m4v) — iTunes / Apple Video", ".m4v"),
    ("ASF (.asf) — Advanced Systems Format", ".asf"),
    ("F4V (.f4v) — Adobe Flash MP4 Video", ".f4v"),
    ("OGV (.ogv) — Ogg Theora Open Video", ".ogv"),
    ("GIF (.gif) — Animated Video Loop", ".gif"),
)

IMAGE_CATALOG: tuple[tuple[str, str], ...] = (
    ("PNG (.png) — Lossless Transparent Image", ".png"),
    ("JPG (.jpg) — Standard JPEG Photo", ".jpg"),
    ("JPEG (.jpeg) — High-Compatibility JPEG", ".jpeg"),
    ("WEBP (.webp) — Modern Compressed Web Image", ".webp"),
    ("BMP (.bmp) — Windows Bitmap Image", ".bmp"),
    ("TIFF (.tiff) — High-Resolution Print Image", ".tiff"),
    ("TIF (.tif) — Tagged Image File", ".tif"),
    ("ICO (.ico) — Windows Multi-Size Application Icon", ".ico"),
    ("GIF (.gif) — Static / Animated GIF Image", ".gif"),
    ("TGA (.tga) — Truevision Targa Graphic", ".tga"),
    ("PPM (.ppm) — Portable Pixmap Image", ".ppm"),
    ("AVIF (.avif) — Next-Gen AV1 Image", ".avif"),
)

#: Catalog lookup keyed by the category pill name.
CATALOGS: dict[str, tuple[tuple[str, str], ...]] = {
    "Audio": AUDIO_CATALOG,
    "Video": VIDEO_CATALOG,
    "Image": IMAGE_CATALOG,
}

#: Output category folder used for each conversion class.
CATEGORY_FOLDERS = {
    "Audio": "Music",
    "Video": "Video",
    "Image": "Images",
}

#: Target formats offered per conversion category (derived from the catalogs).
CATEGORY_FORMATS: dict[str, frozenset[str]] = {
    category: frozenset(extension for _label, extension in items)
    for category, items in CATALOGS.items()
}

#: Every extension the picker will accept (catalog formats + docs/archives).
SUPPORTED_EXTENSIONS = ALL_FORMATS | frozenset(
    extension for items in CATALOGS.values() for _label, extension in items
)

#: Short display label for each target format (used by the hidden batch combo).
FORMAT_LABELS: dict[str, str] = {
    extension: extension.lstrip(".").upper()
    for items in CATALOGS.values()
    for _label, extension in items
}

#: Bitrate choices offered for each lossy audio codec.
AUDIO_BITRATE_CHOICES: dict[str, tuple[str, ...]] = {
    "libmp3lame": ("128k", "192k", "320k"),
    "aac": ("128k", "192k", "256k"),
    "libvorbis": ("128k", "192k", "256k"),
    "libopus": ("64k", "96k", "128k", "192k"),
    "wmav2": ("128k", "192k", "256k"),
    "ac3": ("128k", "192k", "256k"),
    "mp2": ("128k", "192k", "256k"),
}

#: Default bitrate offered for each lossy audio format.
AUDIO_DEFAULT_BITRATE: dict[str, str] = {
    ".mp3": "192k",
    ".aac": "192k",
    ".m4a": "192k",
    ".ogg": "128k",
    ".opus": "128k",
    ".wma": "192k",
    ".ac3": "192k",
    ".mp2": "192k",
}

VIDEO_RESOLUTIONS: tuple[str, ...] = (
    "Original Quality",
    "1080p Full HD",
    "720p HD",
    "480p SD",
    "360p Mobile/WhatsApp Compress",
)
VIDEO_RESOLUTION_HEIGHT: dict[str, int | None] = {
    "Original Quality": None,
    "1080p Full HD": 1080,
    "720p HD": 720,
    "480p SD": 480,
    "360p Mobile/WhatsApp Compress": 360,
}

VIDEO_SPEED_MODES: tuple[str, ...] = (
    "Fast Hardware / Multi-Core",
    "High Compression",
)

FFMPEG_FORMAT_CODEC: dict[str, dict[str, str | None]] = {
    ".mp3": {"audio_codec": "libmp3lame"},
    ".wav": {"audio_codec": "pcm_s16le"},
    ".aac": {"audio_codec": "aac"},
    ".m4a": {"audio_codec": "aac", "container": "ipod"},
    ".flac": {"audio_codec": "flac"},
    ".ogg": {"audio_codec": "libvorbis"},
    ".opus": {"audio_codec": "libopus"},
    ".wma": {"audio_codec": "wmav2", "container": "asf"},
    ".amr": {"audio_codec": "libopencore_amrnb"},
    ".aiff": {"audio_codec": "pcm_s16be"},
    ".ac3": {"audio_codec": "ac3"},
    ".dts": {"audio_codec": "dca"},
    ".mp2": {"audio_codec": "mp2"},
    ".mka": {"audio_codec": "libopus", "container": "matroska"},
    ".mp4": {"video_codec": "libx264", "audio_codec": "aac", "container": "mp4"},
    ".mkv": {"video_codec": "libx264", "audio_codec": "aac", "container": "mkv"},
    ".3gp": {"video_codec": "libx264", "audio_codec": "aac", "container": "3gp"},
    ".3g2": {"video_codec": "libx264", "audio_codec": "aac", "container": "3g2"},
    ".avi": {"video_codec": "mpeg4", "audio_codec": "libmp3lame", "container": "avi"},
    ".mov": {"video_codec": "libx264", "audio_codec": "aac", "container": "mov"},
    ".wmv": {"video_codec": "wmv2", "audio_codec": "wmav2", "container": "asf"},
    ".flv": {"video_codec": "flv", "audio_codec": "libmp3lame", "container": "flv"},
    ".webm": {"video_codec": "libvpx-vp9", "audio_codec": "libopus", "container": "webm"},
    ".mpeg": {"video_codec": "mpeg2video", "audio_codec": "mp2", "container": "mpeg"},
    ".mpg": {"video_codec": "mpeg2video", "audio_codec": "mp2", "container": "mpeg"},
    ".vob": {"video_codec": "mpeg2video", "audio_codec": "mp2", "container": "vob"},
    ".ts": {"video_codec": "libx264", "audio_codec": "aac", "container": "mpegts"},
    ".m2ts": {"video_codec": "libx264", "audio_codec": "aac", "container": "mpegts"},
    ".m4v": {"video_codec": "libx264", "audio_codec": "aac", "container": "mp4"},
    ".asf": {"video_codec": "wmv2", "audio_codec": "wmav2", "container": "asf"},
    ".f4v": {"video_codec": "libx264", "audio_codec": "aac", "container": "mp4"},
    ".ogv": {"video_codec": "libtheora", "audio_codec": "libvorbis", "container": "ogg"},
    ".gif": {"video_codec": "gif", "audio_codec": None, "container": "gif"},
}

AUDIO_EXTENSIONS = frozenset(extension for extension in CATEGORY_FORMATS.get("Audio", frozenset()))

#: Friendly bitrate labels shown in the Quality combo (data stays the raw key).
BITRATE_LABELS: dict[str, str] = {
    "64k": "64 kbps Low",
    "96k": "96 kbps Compact",
    "128k": "128 kbps Compact",
    "192k": "192 kbps Standard",
    "256k": "256 kbps High",
    "320k": "320 kbps Ultra",
}

#: Quick preset buttons rendered as 1-click conversion cards.
QUICK_PRESETS: tuple[tuple[str, str, str, str], ...] = (
    (
        "mp3_192",
        tr("converter.mp3_192"),
        "192 kbps  •  44.1 kHz",
        "Radio MP3",
    ),
    (
        "mp3_320",
        tr("converter.mp3_320"),
        "320 kbps  •  Normalized",
        "Woofer MP3",
    ),
    (
        "mp4",
        tr("converter.mp4"),
        "H.264 + AAC  •  FastStart",
        "Universal MP4",
    ),
    (
        "mobile",
        tr("converter.mobile"),
        "720p MP4  •  Small Size",
        "Mobile Compress",
    ),
)

#: Dynamic Quick Preset cards per category. Each list has exactly four entries
#: keyed by the stable preset keys (so the test-referenced button attributes and
#: enable/disable logic keep working); only the visible title/subtitle and the
#: target extension change when the user switches category.
PRESET_SETS: dict[str, tuple[tuple[str, str, str, str], ...]] = {
    "Audio": (
        ("mp3_192", "Radio MP3", "192 kbps • 44.1 kHz", ".mp3"),
        ("mp3_320", "Woofer MP3", "320 kbps • Normalized", ".mp3"),
        ("mp4", "Lossless FLAC", "Studio Quality", ".flac"),
        ("mobile", "Mobile AAC", "256 kbps • M4A", ".m4a"),
    ),
    "Video": (
        ("mp3_192", "Universal MP4", "H.264 + AAC", ".mp4"),
        ("mp3_320", "HD Matroska", "1080p MKV", ".mkv"),
        ("mp4", "Classic Phone", "3GP • 352×288", ".3gp"),
        ("mobile", "Mobile Compress", "720p MP4", ".mp4"),
    ),
    "Image": (
        ("mp3_192", "Web Optimized", "WEBP • 85%", ".webp"),
        ("mp3_320", "Lossless PNG", "Transparent", ".png"),
        ("mp4", "Standard Photo", "JPG • 90%", ".jpg"),
        ("mobile", "Windows Icon", "ICO • Multi-Size", ".ico"),
    ),
}


def _preset_title_font() -> QFont:
    font = QFont("Segoe UI")
    font.setPointSizeF(13)
    font.setWeight(QFont.Weight.Bold)
    return font


def _preset_sub_font() -> QFont:
    font = QFont("Segoe UI")
    font.setPointSizeF(11)
    return font


class ConverterTaskSignals(QObject):
    progressed = Signal(float)
    succeeded = Signal(str)
    failed = Signal(str)
    cancelled = Signal()
    finished = Signal(object)


class ConverterTask(QRunnable):
    def __init__(
        self,
        source: Path,
        target: Path,
        profile: ConversionProfile,
        audio_bitrate: str | None = None,
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.source = source
        self.target = target
        self.profile = profile
        self.audio_bitrate = audio_bitrate
        self.cancel_event = threading.Event()
        self.signals = ConverterTaskSignals()

    def run(self) -> None:
        try:
            output = MediaConverter().run(
                self.source,
                self.profile,
                target=self.target,
                progress_callback=self.signals.progressed.emit,
                cancel_event=self.cancel_event,
                audio_bitrate=self.audio_bitrate,
            )
        except InterruptedError:
            self.signals.cancelled.emit()
        except Exception as exc:
            self.signals.failed.emit(str(exc))
        else:
            self.signals.succeeded.emit(str(output))
        finally:
            self.signals.finished.emit(self)


class FileDropFrame(QFrame):
    path_dropped = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self.path_dropped.emit(url.toLocalFile())
                event.acceptProposedAction()
                return
        event.ignore()


class UniversalConverterTask(QRunnable):
    def __init__(self, source: Path, target: Path) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.source = source
        self.target = target
        self.cancel_event = threading.Event()
        self.signals = ConverterTaskSignals()

    def run(self) -> None:
        from download_manager.universal_converter import convert_file

        try:
            output = convert_file(
                self.source,
                self.target,
                progress_callback=self.signals.progressed.emit,
                cancel_event=self.cancel_event,
            )
        except InterruptedError:
            self.signals.cancelled.emit()
        except Exception as exc:
            self.signals.failed.emit(str(exc))
        else:
            self.signals.succeeded.emit(str(output))
        finally:
            self.signals.finished.emit(self)


class BatchItemWidget(QWidget):
    """One row in the batch conversion queue showing a file's progress."""

    def __init__(self, source: Path, target: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.source = source
        self.target = target
        self.setMinimumHeight(scale(36))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(scale(10), scale(8), scale(10), scale(8))
        layout.setSpacing(scale(10))

        self.name_label = QLabel(source.name)
        self.name_label.setObjectName("batchItemName")
        self.name_label.setWordWrap(True)

        self.info_label = QLabel(f"{source.suffix.upper()} -> {target.suffix.upper()}")
        self.info_label.setObjectName("batchItemInfo")

        self.progress = QProgressBar()
        self.progress.setObjectName("batchItemProgress")
        self.progress.setAccessibleName(tr("converter.batch_progress", name=source.name))
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFixedHeight(scale(8))
        self.progress.setTextVisible(False)

        self.status_label = QLabel(tr("converter.batch_pending"))
        self.status_label.setObjectName("batchItemStatus")
        self.status_label.setWordWrap(True)

        layout.addWidget(self.name_label, 1)
        layout.addWidget(self.info_label)
        layout.addWidget(self.progress, 1)
        layout.addWidget(self.status_label)


class MediaConverterWidget(QWidget):
    """Local media conversion presets backed by Aurelia's FFmpeg converter."""

    conversion_succeeded = Signal(str)

    def __init__(self, output_dir: str | Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.output_dir = Path(output_dir)
        self._last_output_path: Path | None = None
        self.source: Path | None = None
        self.sources: list[Path] = []
        self._task: ConverterTask | UniversalConverterTask | None = None
        self._batch_tasks: list[ConverterTask] = []
        self._batch_completed = 0
        self._batch_running = False
        self._batch_item_widgets: dict[Path, BatchItemWidget] = {}
        self.setAcceptDrops(True)

        self._current_category = "Audio"
        self._current_format = ".mp3"

        # ------------------------------------------------------------------
        # Root canvas — light background, generously spaced.
        # ------------------------------------------------------------------
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(scale(32), scale(28), scale(32), scale(28))
        root_layout.setSpacing(scale(20))

        # ------------------------------------------------------------------
        # Clean top section header — zero clipping.
        # ------------------------------------------------------------------
        header_card = QFrame()
        header_card.setObjectName("converterHeaderCard")
        header_layout = QVBoxLayout(header_card)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(scale(6))

        heading = QLabel(tr("converter.title"))
        heading.setObjectName("sectionHeading")
        heading.setWordWrap(True)
        header_layout.addWidget(heading)

        intro = QLabel(tr("converter.description"))
        intro.setWordWrap(True)
        intro.setObjectName("panelSubheading")
        self.description_label = intro
        header_layout.addWidget(intro)

        root_layout.addWidget(header_card)

        # ------------------------------------------------------------------
        # Main 2-column workspace.
        # ------------------------------------------------------------------
        workspace = QHBoxLayout()
        workspace.setSpacing(scale(16))
        self._workspace_layout = workspace

        # Left card — File Drop Zone & Batch Queue (58%).
        left_card = QFrame()
        left_card.setObjectName("converterLeftCard")
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(scale(16), scale(16), scale(16), scale(16))
        left_layout.setSpacing(scale(12))

        self.drop_area = FileDropFrame()
        self.drop_area.setObjectName("converterDropArea")
        self.drop_area.setMinimumHeight(scale(105))
        self.drop_area.setMaximumHeight(scale(125))
        self.drop_area.path_dropped.connect(self._on_files_dropped)
        drop_inner = QVBoxLayout(self.drop_area)
        drop_inner.setContentsMargins(scale(20), scale(24), scale(20), scale(24))
        drop_inner.setSpacing(scale(10))
        self.source_label = QLabel(tr("converter.drop_prompt"))
        self.source_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.source_label.setWordWrap(True)
        self.source_label.setObjectName("converterDropLabel")
        drop_inner.addWidget(self.source_label)
        self.browse_button = QPushButton(tr("converter.browse"))
        self.browse_button.clicked.connect(self.browse_files)
        drop_inner.addWidget(self.browse_button, 0, Qt.AlignmentFlag.AlignHCenter)
        left_layout.addWidget(self.drop_area)

        batch_card = QFrame()
        batch_card.setObjectName("converterBatchCard")
        batch_layout = QVBoxLayout(batch_card)
        batch_layout.setContentsMargins(scale(12), scale(12), scale(12), scale(12))
        batch_layout.setSpacing(scale(10))

        batch_header = QHBoxLayout()
        batch_header.setSpacing(scale(8))
        batch_heading = QLabel(tr("converter.batch_heading"))
        batch_heading.setObjectName("panelSubheading")
        batch_header.addWidget(batch_heading)
        batch_header.addStretch(1)
        self.add_files_button = QPushButton(tr("converter.add_files"))
        self.add_files_button.setProperty("class", "proButtonSecondary")
        self.add_files_button.clicked.connect(self.browse_files_multi)
        self.clear_batch_button = QPushButton(tr("converter.clear_batch"))
        self.clear_batch_button.setProperty("class", "proButtonSecondary")
        self.clear_batch_button.clicked.connect(self.clear_batch)
        batch_header.addWidget(self.add_files_button)
        batch_header.addWidget(self.clear_batch_button)
        batch_layout.addLayout(batch_header)

        self.batch_list = QListWidget()
        self.batch_list.setObjectName("converterBatchList")
        self.batch_list.setMinimumHeight(scale(160))
        self.batch_list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.batch_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.batch_list.setSpacing(scale(2))
        self.batch_list.setUniformItemSizes(True)
        batch_layout.addWidget(self.batch_list, 1)
        left_layout.addWidget(batch_card, 1)
        workspace.addWidget(left_card, 58)

        # Legacy controls kept as hidden attributes for API compatibility. The
        # single visible "Convert All" lives in the footer; these never show so
        # they cannot overlap the queue table.
        self.convert_all_button = QPushButton(tr("converter.convert_all"))
        self.convert_all_button.setProperty("class", "proButtonPrimary")
        self.convert_all_button.setEnabled(False)
        self.convert_all_button.clicked.connect(self.start_batch_conversion)
        self.convert_all_button.hide()
        self.convert_selected_button = QPushButton(tr("converter.convert_all"))
        self.convert_selected_button.setProperty("class", "proButtonPrimary")
        self.convert_selected_button.setEnabled(False)
        self.convert_selected_button.clicked.connect(self.start_universal_conversion)
        self.convert_selected_button.hide()
        # Kept visible in the footer so a finished batch can still reveal its
        # output folder.
        self.open_folder_button = QPushButton(tr("converter.open_output_folder"))
        self.open_folder_button.setProperty("class", "proButtonSecondary")
        self.open_folder_button.setEnabled(False)
        self.open_folder_button.clicked.connect(self.open_output_folder)

        # Right card — Target Format, Quality & Quick Presets (42%), wrapped in a
        # borderless scroll area so nothing clips on 720p/768p laptops.
        right_card = QFrame()
        right_card.setObjectName("converterRightCard")
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(scale(16), scale(16), scale(16), scale(16))
        right_layout.setSpacing(scale(12))

        category_heading = QLabel(tr("converter.category"))
        category_heading.setObjectName("panelSubheading")
        right_layout.addWidget(category_heading)

        category_row = QHBoxLayout()
        category_row.setSpacing(scale(8))
        self.category_pills: list[QPushButton] = []
        for category in ("Audio", "Video", "Image"):
            pill = QPushButton(tr(f"converter.category_{category.lower()}"))
            pill.setCheckable(True)
            pill.setProperty("class", "categoryPill")
            pill.setMinimumHeight(scale(34))
            pill.clicked.connect(
                lambda _checked=False, cat=category: self._on_category_pill_clicked(cat)
            )
            category_row.addWidget(pill)
            self.category_pills.append(pill)
        self.category_pills[0].setChecked(True)
        category_row.addStretch(1)
        right_layout.addLayout(category_row)

        # Hidden category combo kept for set_source()/findData back-compat.
        self.category_combo = QComboBox()
        self.category_combo.setVisible(False)
        for category in ("Audio", "Video", "Image"):
            self.category_combo.addItem(tr(f"converter.category_{category.lower()}"), category)
        self.category_combo.setCurrentIndex(0)

        # Hidden per-category format combo (managed by _refresh_formats for the
        # internal _current_format); the visible selector is target_format_combo.
        self.format_combo = QComboBox()
        self.format_combo.setVisible(False)
        self.format_combo.currentIndexChanged.connect(self._on_format_changed)

        selector_card = QFrame()
        selector_card.setObjectName("converterSelectorCard")
        selector_layout = QVBoxLayout(selector_card)
        selector_layout.setContentsMargins(scale(14), scale(12), scale(14), scale(12))
        selector_layout.setSpacing(scale(10))

        target_label = QLabel(tr("converter.format"))
        target_label.setObjectName("panelSubheading")
        self.target_format_combo = QComboBox()
        self.target_format_combo.setObjectName("converterTargetFormat")
        self.target_format_combo.setAccessibleName(tr("converter.format"))
        target_label.setBuddy(self.target_format_combo)
        self.target_format_combo.setMinimumHeight(scale(36))
        self._populate_target_formats("Audio")

        self.quality_label = QLabel(tr("converter.quality"))
        self.quality_label.setObjectName("panelSubheading")
        self.quality_combo = QComboBox()
        self.quality_combo.setAccessibleName(tr("converter.quality"))
        self.quality_label.setBuddy(self.quality_combo)
        self.quality_combo.setMinimumHeight(scale(36))

        # Target Format (62%) and Quality (38%) share one row to save vertical
        # height so the whole panel fits on 720p/768p laptops without scrolling.
        target_quality_row = QHBoxLayout()
        target_quality_row.setSpacing(scale(10))
        target_col = QVBoxLayout()
        target_col.setSpacing(scale(6))
        target_col.addWidget(target_label)
        target_col.addWidget(self.target_format_combo)
        quality_col = QVBoxLayout()
        quality_col.setSpacing(scale(6))
        quality_col.addWidget(self.quality_label)
        quality_col.addWidget(self.quality_combo)
        target_quality_row.addLayout(target_col, 62)
        target_quality_row.addLayout(quality_col, 38)
        selector_layout.addLayout(target_quality_row)

        self.normalize_checkbox = QCheckBox(tr("converter.normalize_volume"))
        self.normalize_checkbox.setObjectName("converterNormalizeCheckbox")
        self.normalize_checkbox.setVisible(False)
        selector_layout.addWidget(self.normalize_checkbox)

        self.resolution_row = QHBoxLayout()
        self.resolution_row.setSpacing(scale(8))
        self.resolution_label = QLabel(tr("converter.resolution"))
        self.resolution_label.setObjectName("panelSubheading")
        self.resolution_combo = QComboBox()
        self.resolution_combo.setAccessibleName(tr("converter.resolution"))
        self.resolution_label.setBuddy(self.resolution_combo)
        self.resolution_combo.setMinimumHeight(scale(36))
        for resolution in VIDEO_RESOLUTIONS:
            self.resolution_combo.addItem(resolution)
        self.resolution_row.addWidget(self.resolution_label)
        self.resolution_row.addWidget(self.resolution_combo, 1)
        self.resolution_row.addStretch(1)
        selector_layout.addLayout(self.resolution_row)

        self.speed_row = QHBoxLayout()
        self.speed_row.setSpacing(scale(8))
        self.speed_label = QLabel(tr("converter.speed_mode"))
        self.speed_label.setObjectName("panelSubheading")
        self.speed_combo = QComboBox()
        self.speed_combo.setAccessibleName(tr("converter.speed_mode"))
        self.speed_label.setBuddy(self.speed_combo)
        self.speed_combo.setMinimumHeight(scale(36))
        for mode in VIDEO_SPEED_MODES:
            self.speed_combo.addItem(mode)
        self.speed_row.addWidget(self.speed_label)
        self.speed_row.addWidget(self.speed_combo, 1)
        self.speed_row.addStretch(1)
        selector_layout.addLayout(self.speed_row)

        right_layout.addWidget(selector_card)

        self.open_folder_checkbox = QCheckBox(tr("converter.open_output_folder"))
        self.open_folder_checkbox.setObjectName("converterOpenFolderCheckbox")
        self.open_folder_checkbox.setChecked(True)
        right_layout.addWidget(self.open_folder_checkbox)

        presets_heading = QLabel(tr("converter.quick_presets"))
        presets_heading.setObjectName("panelSubheading")
        right_layout.addWidget(presets_heading)

        preset_grid = QGridLayout()
        preset_grid.setSpacing(scale(10))
        self._preset_buttons: dict[str, QPushButton] = {}
        self._preset_title_labels: dict[str, QLabel] = {}
        self._preset_sub_labels: dict[str, QLabel] = {}
        for index, (key, label, subtitle, _title) in enumerate(QUICK_PRESETS):
            preset_card = QPushButton()
            preset_card.setObjectName(f"converterPreset{key}")
            preset_card.setProperty("class", "presetCard")
            preset_card.setCheckable(False)
            preset_card.setMinimumHeight(scale(52))
            preset_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            preset_card.setCursor(Qt.CursorShape.PointingHandCursor)
            preset_card.setAccessibleName(f"{label}. {subtitle}")

            preset_inner = QVBoxLayout(preset_card)
            preset_inner.setContentsMargins(scale(8), scale(12), scale(8), scale(12))
            preset_inner.setSpacing(scale(2))

            preset_title = QLabel(label)
            preset_title.setObjectName(f"converterPreset{key}Title")
            preset_title.setWordWrap(True)
            preset_title.setFont(_preset_title_font())
            preset_inner.addWidget(preset_title)

            preset_sub = QLabel(subtitle)
            preset_sub.setObjectName(f"converterPreset{key}Sub")
            preset_sub.setWordWrap(True)
            preset_sub.setFont(_preset_sub_font())
            preset_inner.addWidget(preset_sub)
            preset_card.setText("")

            preset_card.clicked.connect(lambda _checked=False, k=key: self._on_preset_clicked(k))
            row = index // 2
            col = index % 2
            preset_grid.addWidget(preset_card, row, col)
            self._preset_buttons[key] = preset_card
            self._preset_title_labels[key] = preset_title
            self._preset_sub_labels[key] = preset_sub

        # Preserve direct attribute access for backward compatibility (tests reference these).
        self.mp3_192_button = self._preset_buttons["mp3_192"]
        self.mp3_320_button = self._preset_buttons["mp3_320"]
        self.mp4_button = self._preset_buttons["mp4"]
        self.mobile_button = self._preset_buttons["mobile"]
        self._update_presets("Audio")

        right_layout.addLayout(preset_grid)
        right_layout.addStretch(1)

        right_scroll = QScrollArea()
        right_scroll.setObjectName("converterRightScroll")
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.Shape.NoFrame)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right_scroll.setWidget(right_card)
        workspace.addWidget(right_scroll, 42)

        root_layout.addLayout(workspace, 1)

        # ------------------------------------------------------------------
        # Clean bottom progress & action footer.
        # ------------------------------------------------------------------
        footer_card = QFrame()
        footer_card.setObjectName("converterFooterCard")
        footer_layout = QHBoxLayout(footer_card)
        self._footer_layout = footer_layout
        footer_layout.setContentsMargins(scale(20), scale(12), scale(20), scale(12))
        footer_layout.setSpacing(scale(12))

        self.status_label = QLabel(tr("converter.ready"))
        self.status_label.setWordWrap(True)
        self.status_label.setObjectName("panelValue")
        footer_layout.addWidget(self.status_label, 1)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        self.progress.setFixedHeight(scale(10))
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName(tr("converter.progress"))
        footer_layout.addWidget(self.progress, 0)

        self.cancel_button = QPushButton(tr("button.cancel"))
        self.cancel_button.setEnabled(False)
        self.cancel_button.setProperty("class", "proButtonSecondary")
        self.cancel_button.clicked.connect(self.cancel_conversion)
        footer_layout.addWidget(self.cancel_button)

        footer_layout.addWidget(self.open_folder_button)

        self.start_conversion_footer_button = QPushButton(tr("converter.convert_all"))
        self.start_conversion_footer_button.setProperty("class", "proButtonPrimary")
        self.start_conversion_footer_button.setEnabled(False)
        self.start_conversion_footer_button.setMinimumWidth(scale(150))
        self.start_conversion_footer_button.clicked.connect(self.start_universal_conversion)
        footer_layout.addWidget(self.start_conversion_footer_button)

        root_layout.addWidget(footer_card)

        self.apply_theme()

        # Populate the universal selector for the default category.
        self._refresh_formats()
        self._update_quality_controls()
        self._update_category_pills()

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Stack the converter workspace and footer on narrow desktop widths."""
        super().resizeEvent(event)
        narrow = self.width() < scale(900)
        if hasattr(self, "_workspace_layout"):
            self._workspace_layout.setDirection(
                QHBoxLayout.Direction.TopToBottom
                if narrow
                else QHBoxLayout.Direction.LeftToRight
            )
        if hasattr(self, "_footer_layout"):
            self._footer_layout.setDirection(
                QHBoxLayout.Direction.TopToBottom
                if narrow
                else QHBoxLayout.Direction.LeftToRight
            )

    # ------------------------------------------------------------------ #
    # Category pill handling
    # ------------------------------------------------------------------ #
    def _update_category_pills(self) -> None:
        # Rebuild pill->category mapping from text.
        for pill in self.category_pills:
            text = pill.text()
            is_active = False
            for category in ("Audio", "Video", "Image"):
                if text == tr(f"converter.category_{category.lower()}"):
                    is_active = category == self._current_category
                    break
            pill.setChecked(is_active)

    def _on_category_pill_clicked(self, category: str) -> None:
        self._current_category = category
        index = self.category_combo.findData(category)
        if index >= 0:
            self.category_combo.setCurrentIndex(index)
        self._update_category_pills()
        self._populate_target_formats(category)
        self._update_presets(category)
        self._refresh_formats()

    def _active_presets(self) -> tuple[tuple[str, str, str, str], ...]:
        """Return the four preset cards for the current category."""
        return PRESET_SETS.get(self._current_category, PRESET_SETS["Audio"])

    def _update_presets(self, category: str) -> None:
        """Relabel the four Quick Preset cards for *category* (keys stay fixed)."""
        presets = PRESET_SETS.get(category, PRESET_SETS["Audio"])
        for key, title, subtitle, _extension in presets:
            title_label = self._preset_title_labels.get(key)
            sub_label = self._preset_sub_labels.get(key)
            if title_label is not None:
                title_label.setText(title)
            if sub_label is not None:
                sub_label.setText(subtitle)

    def _on_preset_clicked(self, key: str) -> None:
        """Apply the clicked preset by converting to its category-correct target.

        The four preset keys are stable (tests reference them and call
        ``start_conversion`` directly), but a real click routes through the
        universal pipeline so each card produces exactly the format it advertises
        (e.g. Audio "Lossless FLAC" → .flac, Image "Windows Icon" → .ico).
        """
        if self.source is None or self._task is not None or self._batch_running:
            return
        extension = ""
        for preset_key, _title, _subtitle, preset_ext in self._active_presets():
            if preset_key == key:
                extension = preset_ext
                break
        if not extension:
            return
        index = self.target_format_combo.findData(extension)
        if index >= 0:
            self.target_format_combo.setCurrentIndex(index)
        self.start_universal_conversion()

    def _populate_target_formats(self, category: str) -> None:
        """Load *category*'s catalog into the Target format combo (strict).

        Only formats belonging to *category* are listed — Audio never shows
        video/image items and vice-versa. The first entry (the category's
        flagship format) is selected by default.
        """
        catalog = CATALOGS.get(category, AUDIO_CATALOG)
        self.target_format_combo.blockSignals(True)
        self.target_format_combo.clear()
        for label, extension in catalog:
            self.target_format_combo.addItem(label, extension)
        self.target_format_combo.setCurrentIndex(0)
        self.target_format_combo.blockSignals(False)
        self.target_format_combo.setEnabled(self._task is None)

    # ------------------------------------------------------------------ #
    # Universal format & quality selector
    # ------------------------------------------------------------------ #
    def _refresh_formats(self) -> None:
        """Repopulate the format combo for the currently selected category."""
        self.format_combo.blockSignals(True)
        self.format_combo.clear()
        source_suffix = self.source.suffix.lower() if self.source is not None else ""
        for extension in sorted(CATEGORY_FORMATS[self._current_category]):
            if extension == source_suffix:
                continue
            self.format_combo.addItem(FORMAT_LABELS[extension], extension)
        self.format_combo.blockSignals(False)
        if self.format_combo.count() > 0:
            self._current_format = str(self.format_combo.currentData() or ".mp3")
            self.format_combo.setEnabled(True)
        else:
            self.format_combo.setEnabled(False)
        self._update_quality_controls()

    def _on_category_changed(self, _index: int) -> None:
        self._current_category = str(self.category_combo.currentData() or "Audio")
        self._update_category_pills()
        self._refresh_formats()

    def _on_format_changed(self, _index: int) -> None:
        data = self.format_combo.currentData()
        self._current_format = str(data) if data else ".mp3"
        self._update_quality_controls()

    def _update_quality_controls(self) -> None:
        """Show bitrate controls for audio, resolution/speed for video."""
        is_audio = self._current_category == "Audio"
        is_video = self._current_category == "Video"

        self.quality_label.setVisible(is_audio)
        self.quality_combo.setVisible(is_audio)
        self.normalize_checkbox.setVisible(is_audio)
        self.resolution_label.setVisible(is_video)
        self.resolution_combo.setVisible(is_video)
        self.speed_label.setVisible(is_video)
        self.speed_combo.setVisible(is_video)

        self.quality_combo.blockSignals(True)
        self.quality_combo.clear()
        if is_audio:
            codec = str(
                FFMPEG_FORMAT_CODEC.get(self._current_format, {}).get("audio_codec", "libmp3lame")
                or "libmp3lame"
            )
            for bitrate in AUDIO_BITRATE_CHOICES.get(codec, ("128k", "192k", "320k")):
                self.quality_combo.addItem(BITRATE_LABELS.get(bitrate, bitrate))
                self.quality_combo.setItemData(self.quality_combo.count() - 1, bitrate)
            default_bitrate = AUDIO_DEFAULT_BITRATE.get(self._current_format, "192k")
            index = self.quality_combo.findData(default_bitrate)
            if index < 0:
                index = 0
            self.quality_combo.setCurrentIndex(max(0, index))
        self.quality_combo.blockSignals(False)
        self.quality_combo.setEnabled(is_audio)
        self.resolution_combo.setEnabled(is_video)
        self.speed_combo.setEnabled(is_video)

    def selected_quality(self) -> str | None:
        """Return the selected audio bitrate, or None when not applicable."""
        if self._current_category != "Audio":
            return None
        return str(self.quality_combo.currentData() or self.quality_combo.currentText())

    def selected_resolution(self) -> int | None:
        """Return the selected video height, or None for original quality."""
        if self._current_category != "Video":
            return None
        label = self.resolution_combo.currentText()
        return VIDEO_RESOLUTION_HEIGHT.get(label)

    def selected_speed_mode(self) -> str:
        if self._current_category != "Video":
            return "Fast Hardware / Multi-Core"
        return self.speed_combo.currentText()

    def should_normalize(self) -> bool:
        return bool(self.normalize_checkbox.isChecked())

    # ------------------------------------------------------------------ #
    # Source handling (single file + batch)
    # ------------------------------------------------------------------ #
    def set_source(self, path: str | Path) -> bool:
        source = Path(path).expanduser()
        if not source.is_file():
            self.status_label.setText(tr("converter.unsupported"))
            return False
        self.source = source.resolve()
        self.source_label.setText(str(self.source))
        # Sync the universal selector to the detected source category and load
        # that category's catalog (strictly separated by category).
        detected = detect_category(self.source)
        if detected in CATEGORY_FOLDERS:
            self._current_category = detected
            index = self.category_combo.findData(detected)
            if index >= 0:
                self.category_combo.setCurrentIndex(index)
            self._update_category_pills()
        self._populate_target_formats(self._current_category)
        self._update_presets(self._current_category)
        self.convert_selected_button.setEnabled(self._task is None)
        audio_source = self.source.suffix.lower() in {".wav", ".m4a", ".flac"}
        for key, button in self._preset_buttons.items():
            video_preset = key in {"mp4", "mobile"}
            button.setEnabled(self._task is None and not (audio_source and video_preset))
        self.status_label.setText("")
        self._refresh_formats()
        return True

    def _on_files_dropped(self, path: str | Path) -> None:
        self.add_source(Path(path))

    def browse_files(self) -> None:
        extensions = " ".join(f"*{suffix}" for suffix in sorted(SUPPORTED_EXTENSIONS))
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("converter.browse_title"),
            "",
            f"{tr('converter.media_files')} ({extensions});;{tr('converter.all_files')} (*)",
        )
        if path:
            self.set_source(path)

    def browse_files_multi(self) -> None:
        extensions = " ".join(f"*{suffix}" for suffix in sorted(SUPPORTED_EXTENSIONS))
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            tr("converter.browse_title"),
            "",
            f"{tr('converter.media_files')} ({extensions});;{tr('converter.all_files')} (*)",
        )
        for path in paths:
            self.add_source(Path(path))

    def add_source(self, path: Path) -> None:
        source = path.expanduser()
        if not source.is_file() or source in self.sources:
            return
        self.sources.append(source.resolve())
        row = BatchItemWidget(source, self._target_for(source))
        item = QListWidgetItem(self.batch_list)
        item.setSizeHint(row.sizeHint())
        self.batch_list.addItem(item)
        self.batch_list.setItemWidget(item, row)
        self._batch_item_widgets[source.resolve()] = row
        self.convert_all_button.setEnabled(len(self.sources) > 0 and not self._batch_running)
        self.start_conversion_footer_button.setEnabled(
            len(self.sources) > 0 and not self._batch_running
        )
        if self.source is None:
            self.set_source(source)

    def _target_for(self, source: Path) -> Path:
        """Build the target path for *source* using the current format settings."""
        category = self._current_category
        output_dir = category_directory(self.output_dir, CATEGORY_FOLDERS[category])
        extension = self._current_format
        target = output_dir / f"{source.stem} (converted){extension}"
        return target

    def clear_batch(self) -> None:
        self.batch_list.clear()
        self.sources = []
        self._batch_item_widgets = {}
        self._batch_tasks = []
        self._batch_completed = 0
        self._batch_running = False
        self.convert_all_button.setEnabled(False)
        self.start_conversion_footer_button.setEnabled(False)
        self.open_folder_button.setEnabled(False)
        self.source = None
        self.source_label.setText(tr("converter.drop_prompt"))

    def open_output_folder(self) -> None:
        if self._last_output_path is not None and self._last_output_path.exists():
            output_dir = self._last_output_path.parent
        else:
            category = self._current_category
            output_dir = category_directory(
                self.output_dir,
                CATEGORY_FOLDERS[category],
            )
        output_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(output_dir))
        except (AttributeError, OSError):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(output_dir)))

    # ------------------------------------------------------------------ #
    # Profile building for the universal selector
    # ------------------------------------------------------------------ #
    def _profile_for_format(self, extension: str, bitrate: str | None = None) -> ConversionProfile:
        """Build a ConversionProfile for the chosen target format."""
        spec = FFMPEG_FORMAT_CODEC.get(extension, {})
        audio_only = extension in AUDIO_EXTENSIONS
        if extension == ".gif":
            audio_only = False
        height = self.selected_resolution() if not audio_only else None
        crf = 20 if self.selected_speed_mode() == "High Compression" else 23
        preset = "slow" if self.selected_speed_mode() == "High Compression" else "ultrafast"
        return ConversionProfile(
            key=f"universal-{extension.lstrip('.')}",
            label=FORMAT_LABELS[extension],
            extension=extension,
            container=str(spec.get("container") or extension.lstrip(".")),
            audio_only=audio_only,
            video_codec=spec.get("video_codec"),
            audio_codec=spec.get("audio_codec"),
            height=height,
            crf=crf,
            preset=preset,
            audio_bitrate=bitrate or AUDIO_DEFAULT_BITRATE.get(extension, "192k"),
            audio_sample_rate=44100 if extension == ".mp3" else None,
            audio_channels=2 if extension == ".mp3" else None,
            id3v2_version="3" if extension == ".mp3" else None,
        )

    # ------------------------------------------------------------------ #
    # Single-file conversions (existing API retained)
    # ------------------------------------------------------------------ #
    def _profile_for(self, preset: str) -> tuple[ConversionProfile, str, str, str | None]:
        if preset in {"mp3_192", "mp3_320"}:
            bitrate = "192k" if preset == "mp3_192" else "320k"
            return (
                ConversionProfile(
                    preset,
                    tr(f"converter.{preset}"),
                    ".mp3",
                    "mp3",
                    audio_only=True,
                    audio_codec="libmp3lame",
                    audio_bitrate=bitrate,
                    audio_sample_rate=44100,
                    audio_channels=2,
                    id3v2_version="3",
                    bitrate_options=("192k", "320k"),
                ),
                "Music",
                f" ({bitrate})",
                bitrate,
            )
        if preset == "mp4":
            return (
                ConversionProfile("quick-mp4", tr("converter.mp4"), ".mp4", "mp4"),
                "Video",
                " (Universal MP4)",
                None,
            )
        if preset == "mobile":
            return (
                ConversionProfile(
                    "mobile-720p",
                    tr("converter.mobile"),
                    ".mp4",
                    "mp4",
                    height=720,
                    crf=26,
                    preset="ultrafast",
                ),
                "Video",
                " (Mobile 720p)",
                None,
            )
        raise ValueError(f"Unknown converter preset: {preset}")

    def start_conversion(self, preset: str) -> None:
        if self.source is None or self._task is not None or self._batch_running:
            return
        profile, category, suffix, bitrate = self._profile_for(preset)
        output_dir = category_directory(self.output_dir, category)
        target = output_dir / f"{self.source.stem}{suffix}{profile.extension}"
        task = ConverterTask(self.source, target, profile, bitrate)
        self._task = task
        task.signals.progressed.connect(self._on_progress)
        task.signals.succeeded.connect(self._on_success)
        task.signals.failed.connect(self._on_failure)
        task.signals.cancelled.connect(lambda: self.status_label.setText(tr("converter.cancelled")))
        task.signals.finished.connect(self._on_finished)
        self.progress.setValue(0)
        self.progress.setFormat("%p%")
        self.progress.setVisible(True)
        self.cancel_button.setEnabled(True)
        for button in self._preset_buttons.values():
            button.setEnabled(False)
        self.status_label.setText(tr("converter.running"))
        self.start_conversion_footer_button.setEnabled(False)
        QThreadPool.globalInstance().start(task)

    def start_universal_conversion(self) -> None:
        if self.source is None or self._task is not None or self._batch_running:
            return
        extension = str(self.target_format_combo.currentData() or "")
        if not extension:
            # Fallback: parse "(.ext)" from the display label.
            import re

            match = re.search(r"\((\.[a-z0-9]+)\)", self.target_format_combo.currentText())
            extension = match.group(1) if match else ""
        if not extension:
            return
        # Save strictly to the selected category's folder (Audio→Music,
        # Video→Video, Image→Images), regardless of the source type.
        category_name = CATEGORY_FOLDERS.get(self._current_category, "General")
        output_dir = category_directory(self.output_dir, category_name)
        target = output_dir / f"{self.source.stem} (converted){extension}"

        task = UniversalConverterTask(self.source, target)
        self._task = task
        task.signals.progressed.connect(self._on_progress)
        task.signals.succeeded.connect(self._on_success)
        task.signals.failed.connect(self._on_failure)
        task.signals.cancelled.connect(lambda: self.status_label.setText(tr("converter.cancelled")))
        task.signals.finished.connect(self._on_finished)
        self.progress.setValue(0)
        self.progress.setFormat("%p%")
        self.progress.setVisible(True)
        self.cancel_button.setEnabled(True)
        self.convert_selected_button.setEnabled(False)
        self.target_format_combo.setEnabled(False)
        self.start_conversion_footer_button.setEnabled(False)
        for button in self._preset_buttons.values():
            button.setEnabled(False)
        self.status_label.setText(tr("converter.running"))
        QThreadPool.globalInstance().start(task)

    # ------------------------------------------------------------------ #
    # Batch conversion
    # ------------------------------------------------------------------ #
    def start_batch_conversion(self) -> None:
        if not self.sources or self._batch_running or self._task is not None:
            return
        self._batch_running = True
        self._batch_completed = 0
        self.convert_all_button.setEnabled(False)
        self.start_conversion_footer_button.setEnabled(False)
        self.open_folder_button.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.cancel_button.setEnabled(True)
        self.status_label.setText(tr("converter.running"))
        bitrate = self.selected_quality()
        for source in self.sources:
            extension = self._current_format
            profile = self._profile_for_format(extension, bitrate)
            target = self._target_for(source)
            task = ConverterTask(source, target, profile, bitrate)
            self._batch_tasks.append(task)
            row = self._batch_item_widgets.get(source.resolve())
            if row is not None:
                task.signals.progressed.connect(
                    lambda fraction, r=row: self._on_batch_progress(r, fraction)
                )
                task.signals.succeeded.connect(lambda _path, r=row: self._on_batch_succeeded(r))
                task.signals.failed.connect(lambda _err, r=row: self._on_batch_failed(r))
                task.signals.finished.connect(self._on_batch_task_finished)
                row.status_label.setText(tr("converter.batch_queued"))
            QThreadPool.globalInstance().start(task)

    def _on_batch_progress(self, row: BatchItemWidget, fraction: float) -> None:
        row.progress.setValue(round(fraction * 100))

    def _on_batch_succeeded(self, row: BatchItemWidget) -> None:
        self._last_output_path = row.target
        row.progress.setValue(100)
        row.status_label.setText(tr("converter.batch_done"))

    def _on_batch_failed(self, row: BatchItemWidget) -> None:
        row.status_label.setText(tr("converter.batch_failed"))

    def _on_batch_task_finished(self, _task: object) -> None:
        self._batch_completed += 1
        total = len(self.sources)
        if total > 0:
            self.progress.setValue(int(100 * self._batch_completed / total))
        if self._batch_completed >= total:
            self._batch_running = False
            self.progress.setVisible(False)
            self.cancel_button.setEnabled(False)
            self.convert_all_button.setEnabled(False)
            self.start_conversion_footer_button.setEnabled(False)
            self.open_folder_button.setEnabled(True)
            self.status_label.setText(tr("converter.batch_complete"))

    def cancel_conversion(self) -> None:
        if self._task is not None:
            self._task.cancel_event.set()
            self.cancel_button.setEnabled(False)
        for task in self._batch_tasks:
            task.cancel_event.set()

    def _on_progress(self, fraction: float) -> None:
        self.progress.setValue(round(fraction * 100))

    def _on_success(self, path: str) -> None:
        self._last_output_path = Path(path)
        self.open_folder_button.setEnabled(True)
        self.status_label.setText(tr("converter.done", name=Path(path).name))
        self.conversion_succeeded.emit(path)

    def _on_failure(self, error: str) -> None:
        self.status_label.setText(tr("converter.failed", error=error))

    def _on_finished(self, task: object) -> None:
        if task is not self._task:
            return
        self._task = None
        self.progress.setVisible(False)
        self.cancel_button.setEnabled(False)
        audio_source = self.source is not None and self.source.suffix.lower() in {
            ".wav",
            ".m4a",
            ".flac",
        }
        for key, button in self._preset_buttons.items():
            button.setEnabled(
                self.source is not None and not (audio_source and key in {"mp4", "mobile"})
            )
        if self.source is not None:
            has_formats = self.target_format_combo.count() > 0
            self.target_format_combo.setEnabled(has_formats)
            self.convert_selected_button.setEnabled(has_formats)
        self.start_conversion_footer_button.setEnabled(
            self.source is not None and self._task is None
        )

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        for path in paths:
            self.add_source(path)
        if paths and self.set_source(paths[0]):
            event.acceptProposedAction()
        else:
            event.ignore()

    def apply_theme(self) -> None:
        theme = Theme(mode=current_theme())
        p = theme.palette
        is_dark = theme.mode == "dark"
        card_bg = CARD_SURFACE if is_dark else p["surface"]
        card_border = LIGHT_BORDER if is_dark else p["border"]
        input_bg = INPUT_SURFACE if is_dark else p["input_bg"]
        sunken_bg = SUNKEN_SURFACE if is_dark else p["surface_raised"]
        hover_bg = SLATE_800 if is_dark else p["border"]
        text_primary = TEXT_BRIGHT if is_dark else p["text_primary"]
        text_muted = TEXT_MUTED_DARK if is_dark else p["text_muted"]
        accent = COBALT_BLUE if is_dark else p["primary"]
        accent_alt = LIGHT_ACCENT if is_dark else p["primary_hover"]
        deep_accent = DEEP_BLUE if is_dark else p["primary_light"]
        drop_border = DEEP_BLUE if is_dark else p["primary"]
        success = EMERALD_GREEN if is_dark else p["success"]
        selected_text = "#FFFFFF" if is_dark else p["text_primary"]
        self.setStyleSheet(
            f"""
            QFrame#converterHeaderCard {{
                background: transparent;
                border: none;
                border-radius: 0;
            }}
            QLabel, QCheckBox {{
                background: transparent;
                border: none;
            }}
            QCheckBox::indicator {{
                width: {scale(18)}px;
                height: {scale(18)}px;
                border: 2px solid {card_border};
                border-radius: {scale(4)}px;
                background: {input_bg};
            }}
            QCheckBox::indicator:checked {{
                background: {accent};
                border-color: {accent};
            }}
            QFrame#converterLeftCard, QFrame#converterRightCard,
            QFrame#converterFooterCard {{
                background: {card_bg};
                border: 1px solid {card_border};
                border-radius: {scale(10)}px;
            }}
            QFrame#converterDropArea {{
                border: 2px dashed {drop_border};
                border-radius: {scale(10)}px;
                background: {sunken_bg};
            }}
            QFrame#converterDropArea:focus {{
                border-color: {accent};
            }}
            QFrame#converterSelectorCard, QFrame#converterBatchCard {{
                background: {card_bg};
                border: 1px solid {card_border};
                border-radius: {scale(10)}px;
            }}
            QProgressBar#batchItemProgress {{
                background: {sunken_bg};
                border: 0;
                border-radius: {scale(4)}px;
            }}
            QProgressBar#batchItemProgress::chunk {{
                background: {accent};
                border-radius: {scale(4)}px;
            }}
            QPushButton.proButtonPrimary {{
                background: {accent_alt};
                color: #FFFFFF;
                border: 0;
                border-radius: {scale(8)}px;
                font-weight: 700;
                min-height: {scale(36)}px;
            }}
            QPushButton.proButtonPrimary:hover {{
                background: {accent};
            }}
            QPushButton.proButtonPrimary:disabled {{
                background: {sunken_bg};
                color: {text_muted};
            }}
            QPushButton.proButtonSecondary {{
                background: {input_bg};
                color: {text_primary};
                border: 1px solid {card_border};
                border-radius: {scale(8)}px;
                font-weight: 600;
                min-height: {scale(36)}px;
            }}
            QPushButton.proButtonSecondary:hover {{
                background: {hover_bg};
            }}
            QPushButton.proButtonSecondary:disabled {{
                background: {sunken_bg};
                color: {text_muted};
                border-color: {card_border};
            }}
            QPushButton.categoryPill {{
                background: {hover_bg};
                color: {text_primary};
                border: 1px solid {card_border};
                border-radius: {scale(17)}px;
                font-weight: 600;
                font-size: 12px;
                padding: 0 {scale(14)}px;
                min-height: {scale(34)}px;
            }}
            QPushButton.categoryPill:checked {{
                background: {deep_accent};
                color: {selected_text};
                border-color: {accent};
            }}
            QPushButton.categoryPill:hover:!checked {{
                background: {input_bg};
            }}
            QPushButton.presetCard {{
                background: {input_bg};
                color: {text_primary};
                border: 1px solid {card_border};
                border-radius: {scale(10)}px;
                text-align: left;
            }}
            QPushButton.presetCard:hover {{
                background: {deep_accent};
                border-color: {accent};
            }}
            QListWidget#converterBatchList {{
                background: {sunken_bg};
                color: {text_primary};
                border: 1px solid {card_border};
                border-radius: {scale(6)}px;
                outline: 0;
            }}
            QListWidget#converterBatchList::item {{
                background: transparent;
                border: none;
                padding: {scale(4)}px {scale(8)}px;
                min-height: {scale(36)}px;
            }}
            QListWidget#converterBatchList::item:selected {{
                background: {deep_accent};
            }}
            QWidget#batchItemName {{
                color: {text_primary};
                font-size: 12px;
                font-weight: 600;
            }}
            QWidget#batchItemInfo {{
                color: {text_muted};
                font-size: 11px;
            }}
            QWidget#batchItemStatus {{
                color: {text_muted};
                font-size: 11px;
            }}
            QLabel#converterDropLabel {{
                color: {text_primary};
                font-size: 13px;
            }}
            QProgressBar {{
                background: {sunken_bg};
                border: 0;
                border-radius: {scale(5)}px;
                height: {scale(10)}px;
            }}
            QProgressBar::chunk {{
                background: {accent};
                border-radius: {scale(5)}px;
            }}
            QProgressBar[state="complete"]::chunk {{
                background: {success};
            }}
            """
        )

    def retranslate(self) -> None:
        self.description_label.setText(tr("converter.description"))
        if self.source is None:
            self.source_label.setText(tr("converter.drop_prompt"))
        self.browse_button.setText(tr("converter.browse"))
        # Preset cards use child QLabels (title + subtitle); update those rather
        # than the button text so the two never overlap.
        self._update_presets(self._current_category)
        self.progress.setAccessibleName(tr("converter.progress"))
        self.cancel_button.setText(tr("button.cancel"))
