from __future__ import annotations

import re

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QCloseEvent, QDragEnterEvent, QDragLeaveEvent, QDropEvent, QMouseEvent
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from download_manager.i18n import tr
from download_manager.ui.theme import build_stylesheet, scale

_URL_RE = re.compile(r"https?://[^\s<>]+", re.IGNORECASE)
_HTML_URL_RE = re.compile(r'(?:src|href)\s*=\s*["\'](https?://[^"\']+)["\']', re.IGNORECASE)


def _extract_html_url(fragment: str) -> str:
    match = _HTML_URL_RE.search(str(fragment or ""))
    return match.group(1) if match else ""


class FloatingDropZone(QWidget):
    url_dropped = Signal(str)
    position_changed = Signal(int, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("drop_zone.title"))
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAcceptDrops(True)
        self.setFixedSize(scale(220), scale(76))

        card = QWidget(self)
        card.setObjectName("dropZoneCard")
        card.setGeometry(0, 0, self.width(), self.height())
        layout = QVBoxLayout(card)
        layout.setContentsMargins(scale(14), scale(10), scale(14), scale(10))
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.label = QLabel(tr("drop_zone.prompt"))
        self.label.setObjectName("dropZoneLabel")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.label)

        self._drag_pos: QPoint | None = None
        self.apply_theme()

    def apply_theme(self, theme_name: str = "") -> None:
        del theme_name
        self.setStyleSheet(build_stylesheet())

    @staticmethod
    def extract_url(text: str) -> str:
        match = _URL_RE.search(str(text or ""))
        return match.group(0) if match else ""

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        mime = getattr(event, "mimeData", lambda: None)()
        if mime is not None and (
            mime.hasUrls() or mime.hasText() or mime.hasHtml() or mime.hasImage()
        ):
            event.acceptProposedAction()
            self.label.setText(tr("drop_zone.release"))
        else:
            event.ignore()

    def dragLeaveEvent(self, _event: QDragLeaveEvent) -> None:
        self.label.setText(tr("drop_zone.prompt"))

    def dropEvent(self, event: QDropEvent) -> None:
        mime = getattr(event, "mimeData", lambda: None)()
        url = ""
        if mime is not None:
            for qurl in mime.urls():
                candidate = qurl.toString().strip()
                if candidate.lower().startswith(("http://", "https://")):
                    url = candidate
                    break
            if not url and mime.hasText():
                text = mime.text().strip()
                match = _URL_RE.search(text)
                if match:
                    url = match.group(0)
            if not url and mime.hasHtml():
                url = _extract_html_url(mime.html())
        self.label.setText(tr("drop_zone.prompt"))
        if url:
            self.url_dropped.emit(url)
            event.acceptProposedAction()
        else:
            event.ignore()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_pos = None
        position = self.pos()
        self.position_changed.emit(position.x(), position.y())
        super().mouseReleaseEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        position = self.pos()
        self.position_changed.emit(position.x(), position.y())
        super().closeEvent(event)


DropZoneWidget = FloatingDropZone
DropZone = FloatingDropZone
