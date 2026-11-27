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

"""Completion popup shown outside the main window when Aurelia runs in the
background.

When a download finishes while the main window is hidden (minimised to tray or
otherwise out of sight), this dialog appears on screen so the user is not left
wondering whether anything happened. It is deliberately *not* shown when the
main window is visible -- the queue itself is the source of truth there.

The Start button restores the main window; Close simply dismisses the popup.
Everything is presentation: intent is reported through signals so the window
stays in control of what happens next.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from download_manager.i18n import tr
from download_manager.ui.theme import scale


class CompletionPopup(QDialog):
    """Outside-window notification that a download has finished.

    Shown only when the main window is not visible, so a user working in
    another application still learns that Aurelia has completed a transfer.
    """

    start_requested = Signal()
    open_requested = Signal()
    dismissed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("completion_popup.title"))
        self.setObjectName("completionPopup")
        # A tool window never appears on the taskbar and never steals focus from
        # whatever the user is actually doing when the popup lands.
        self.setWindowFlag(Qt.WindowType.Tool, True)
        self.setModal(False)
        self.setMinimumWidth(scale(340))

        self._filename = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(scale(16), scale(14), scale(16), scale(14))
        layout.setSpacing(scale(12))

        self.heading = QLabel(tr("completion_popup.title"))
        self.heading.setObjectName("panelHeading")
        self.heading.setWordWrap(True)
        layout.addWidget(self.heading)

        self.message = QLabel()
        self.message.setObjectName("panelSubheading")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

        buttons = QHBoxLayout()
        buttons.setSpacing(scale(8))

        self.start_button = QPushButton(tr("completion_popup.start_button"))
        self.start_button.setObjectName("primaryAction")
        self.start_button.clicked.connect(self.start_requested.emit)
        buttons.addWidget(self.start_button)

        self.open_button = QPushButton(tr("completion_popup.open_button"))
        self.open_button.setObjectName("secondary")
        self.open_button.clicked.connect(self.open_requested.emit)
        buttons.addWidget(self.open_button)

        buttons.addStretch(1)

        self.close_button = QPushButton(tr("completion_popup.close_button"))
        self.close_button.setObjectName("secondary")
        self.close_button.clicked.connect(self._dismiss)
        buttons.addWidget(self.close_button)

        layout.addLayout(buttons)

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------

    def track(self, filename: str) -> None:
        """Announce that the download of *filename* has finished."""
        self._filename = filename
        self.message.setText(tr("completion_popup.message", filename=filename))

    def _dismiss(self) -> None:
        self.dismissed.emit()
        self.hide()

    @property
    def filename(self) -> str:
        return self._filename

    def closeEvent(self, event: object) -> None:
        # Dismissing the popup is not cancelling anything; only the panel is
        # reported as gone.
        self.dismissed.emit()
        super().closeEvent(event)  # type: ignore[arg-type]
