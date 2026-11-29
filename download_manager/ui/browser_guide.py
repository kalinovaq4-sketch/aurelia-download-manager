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

"""Dialog that tells the user how to load the browser capture extension.

The installer used to run the setup helper, which copied the files and opened a
few browser tabs while writing the only instruction the user needed into a log
that a windowed build never shows. This dialog is that instruction, on screen.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from download_manager.i18n import tr
from download_manager.ui.theme import (
    SURFACE_SUNKEN,
    TEXT_MUTED,
    TEXT_SECONDARY,
    WARNING,
    css_color,
    scale,
)
from download_manager.ui.widgets import icon_button

if TYPE_CHECKING:
    from download_manager.browser_setup import BrowserGuide

#: Dialog result meaning "the user asked to open the extension pages".
OPEN_PAGES_RESULT = 1

_WINDOWS = "win32"
_DARWIN = "darwin"


def _reveal_folder(path: Path) -> None:
    """Show *path* in the platform's file manager.

    The platform tests compare against module constants rather than literals: the
    project enables ``warn_unreachable`` and mypy infers the build platform, so
    an inline ``sys.platform == "win32"`` would make every other branch dead
    code, and those branches would stop being type-checked.
    """
    if sys.platform == _WINDOWS:
        os.startfile(path)
        return

    opener = "open" if sys.platform == _DARWIN else "xdg-open"
    with contextlib.suppress(OSError):
        subprocess.Popen([opener, str(path)])


class BrowserGuideDialog(QDialog):
    """Shows the extension folder and the steps for each detected browser."""

    def __init__(
        self,
        extension_dir: Path,
        guides: list[BrowserGuide],
        bridge_running: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.extension_dir = Path(extension_dir)
        self.guides = guides
        self.bridge_running = bridge_running

        self.setWindowTitle(tr("browser.guide.title"))
        self.setObjectName("browserGuideDialog")
        self.setMinimumSize(scale(620), scale(520))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(scale(24), scale(24), scale(24), scale(24))
        layout.setSpacing(scale(16))

        layout.addWidget(self._build_header())
        layout.addWidget(self._build_folder_card())
        layout.addWidget(self._build_steps_card(), 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(scale(8))
        self.copy_button = QPushButton(tr("browser.guide.copy_path"))
        self.copy_button.clicked.connect(self._copy_path)
        buttons.addWidget(self.copy_button)

        self.open_folder_button = QPushButton(tr("browser.guide.open_folder"))
        self.open_folder_button.clicked.connect(self._open_folder)
        buttons.addWidget(self.open_folder_button)

        buttons.addStretch(1)
        layout.addLayout(buttons)

        action_row = QHBoxLayout()
        action_row.setSpacing(scale(8))
        # Only offered when at least one browser can actually keep the extension.
        self.open_pages_button = QPushButton(tr("browser.guide.open_pages"))
        self.open_pages_button.setDefault(True)
        self.open_pages_button.setEnabled(any(guide.persistent for guide in guides))
        self.open_pages_button.clicked.connect(self._accept_open_pages)
        action_row.addWidget(self.open_pages_button)
        action_row.addStretch(1)

        close_button = icon_button("", "close", object_name="closeButton")
        close_button.setToolTip(tr("browser.guide.close"))
        close_button.clicked.connect(self.reject)
        action_row.addWidget(close_button)
        layout.addLayout(action_row)

    # ------------------------------------------------------------------
    # Sections
    # ------------------------------------------------------------------
    def _build_header(self) -> QWidget:
        header = QWidget()
        box = QVBoxLayout(header)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(scale(4))

        title = QLabel(tr("browser.guide.heading"))
        font = title.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.15)
        title.setFont(font)
        box.addWidget(title)

        intro = QLabel(tr("browser.guide.intro"))
        intro.setWordWrap(True)
        intro.setStyleSheet(f"color: {TEXT_SECONDARY};")
        box.addWidget(intro)
        return header

    def _build_folder_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("metricCard")
        box = QVBoxLayout(card)
        box.setContentsMargins(scale(16), scale(12), scale(16), scale(12))
        box.setSpacing(scale(8))

        label = QLabel(tr("browser.guide.folder_label"))
        label.setStyleSheet(f"color: {TEXT_MUTED};")
        box.addWidget(label)

        row = QHBoxLayout()
        row.setSpacing(scale(8))
        # Read-only rather than plain text so the user can select and copy the
        # path; a label cannot be selected and this path is the one thing they
        # must be able to retype into a file picker.
        self.path_edit = QLineEdit(str(self.extension_dir))
        self.path_edit.setReadOnly(True)
        self.path_edit.setCursorPosition(0)
        self.path_edit.setToolTip(tr("browser.guide.folder_label"))
        row.addWidget(self.path_edit, 1)
        box.addLayout(row)

        status = QLabel()
        self.status_label = status
        status.setWordWrap(True)
        if self.bridge_running:
            status.setText(tr("browser.guide.bridge_running"))
            status.setStyleSheet(f"color: {css_color('#54c995').name()};")
        else:
            status.setText(tr("browser.guide.bridge_stopped"))
            status.setStyleSheet(f"color: {css_color(WARNING).name()};")
        box.addWidget(status)
        return card

    def _build_steps_card(self) -> QWidget:
        wrapper = QWidget()
        box = QVBoxLayout(wrapper)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(scale(8))

        self.browser_headings: list[QLabel] = []
        self.step_labels: list[QLabel] = []
        self.warning_labels: list[QLabel] = []

        if not self.guides:
            empty = QLabel(tr("browser.guide.no_browser"))
            empty.setWordWrap(True)
            empty.setStyleSheet(f"color: {TEXT_MUTED};")
            box.addWidget(empty)
            box.addStretch(1)
            return wrapper

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"background: {SURFACE_SUNKEN};")
        inner = QWidget()
        inner_box = QVBoxLayout(inner)
        inner_box.setContentsMargins(scale(12), scale(12), scale(12), scale(12))
        inner_box.setSpacing(scale(16))

        for guide in self.guides:
            inner_box.addWidget(self._build_browser_block(guide))
        inner_box.addStretch(1)

        scroll.setWidget(inner)
        box.addWidget(scroll)
        return wrapper

    def _build_browser_block(self, guide: BrowserGuide) -> QWidget:
        block = QWidget()
        box = QVBoxLayout(block)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(scale(6))

        heading = QLabel(guide.name)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        self.browser_headings.append(heading)
        box.addWidget(heading)

        if not guide.persistent:
            warning = QLabel(tr("browser.guide.temporary_warning"))
            warning.setWordWrap(True)
            warning.setStyleSheet(f"color: {css_color(WARNING).name()};")
            self.warning_labels.append(warning)
            box.addWidget(warning)

        for index, key in enumerate(guide.steps, start=1):
            step = QLabel(f"{index}. {tr(key, page=guide.page, browser=guide.name)}")
            step.setWordWrap(True)
            step.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.step_labels.append(step)
            box.addWidget(step)

        return block

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def _copy_path(self) -> None:
        clipboard = QGuiApplication.clipboard()
        clipboard.setText(str(self.extension_dir))
        self.copy_button.setText(tr("browser.guide.copied"))

    def _open_folder(self) -> None:
        _reveal_folder(self.extension_dir)

    def _accept_open_pages(self) -> None:
        self.done(OPEN_PAGES_RESULT)


def show_browser_setup_error(message: str) -> int:
    """Report a failed extension copy when no dialog can be built."""
    box = QMessageBox()
    box.setWindowTitle(tr("browser.guide.title"))
    box.setIcon(QMessageBox.Icon.Warning)
    box.setText(tr("browser.guide.copy_failed"))
    box.setInformativeText(message)
    box.exec()
    return 1
