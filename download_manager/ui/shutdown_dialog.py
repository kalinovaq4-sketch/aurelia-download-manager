from __future__ import annotations

import os
import subprocess

from PySide6.QtCore import QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from download_manager.i18n import tr


class ShutdownCountdownDialog(QDialog):
    def __init__(self, action: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.action = action
        self.seconds = 15
        self.setWindowTitle(tr("completion.countdown_title"))
        self.setModal(True)
        self.setMinimumWidth(360)

        root = QVBoxLayout(self)
        self.label = QLabel()
        self.label.setWordWrap(True)
        root.addWidget(self.label)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._update_text()
        self._timer.start(1000)

    def _update_text(self) -> None:
        operation = (
            tr("completion.shutdown") if self.action == "shutdown" else tr("completion.sleep")
        )
        self.label.setText(tr("completion.countdown", operation=operation, seconds=self.seconds))

    def _tick(self) -> None:
        self.seconds -= 1
        if self.seconds <= 0:
            self._timer.stop()
            self.accept()
            self._execute_action()
            return
        self._update_text()

    def reject(self) -> None:
        self._timer.stop()
        super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._timer.stop()
        super().closeEvent(event)

    def _execute_action(self) -> None:
        if os.name != "nt":
            return
        if self.action == "sleep":
            subprocess.run(
                ["rundll32.exe", "powrprof.dll,SetSuspendState", "0", "1", "0"],
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        elif self.action == "shutdown":
            subprocess.run(
                ["shutdown.exe", "/s", "/t", "0"],
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
