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

"""Coordinator for application and extractor update checks/installs."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QThreadPool
from PySide6.QtWidgets import QMessageBox

from download_manager.__version__ import __version__
from download_manager.i18n import tr

if TYPE_CHECKING:
    from download_manager.ui.main_window import DownloadWindow

logger = logging.getLogger(__name__)


class UpdateCoordinator(QObject):
    """Runs update checks and installs off the GUI thread."""

    def __init__(self, window: DownloadWindow) -> None:
        super().__init__(window)
        self._window = window

    def check_updates(self) -> None:
        from download_manager import updater

        window = self._window
        task = updater.UpdateCheckerTask()
        window._update_tasks.add(task)

        def checked(info: updater.UpdateInfo) -> None:
            window._update_tasks.discard(task)
            app_newer = bool(
                info.app_version and updater.compare_versions(info.app_version, __version__) > 0
            )
            local_extractor = updater.installed_extractor_version() or str(
                window.database.get_setting("extractor_version", "0.0.0")
            )
            extractor_newer = bool(
                info.extractor_version
                and updater.compare_versions(info.extractor_version, local_extractor) > 0
            )
            if not app_newer and not extractor_newer:
                QMessageBox.information(
                    window,
                    tr("update.uptodate_title"),
                    tr("update.uptodate_message"),
                )
                return

            message = info.release_notes or ""
            box = QMessageBox(window)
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
                    self.download_and_install_app(info.app_url)
                elif extractor_newer and clicked_text == tr("updates.update_extractor"):
                    self.update_extractor(info)

        def failed(error: str) -> None:
            window._update_tasks.discard(task)
            logger.warning("Update check failed: %s", error)
            QMessageBox.information(
                window,
                tr("update.uptodate_title"),
                tr("updates.error", error=error),
            )

        task.signals.checked.connect(checked)
        task.signals.failed.connect(failed)
        QThreadPool.globalInstance().start(task)

    def start_update_action(
        self,
        action: Callable[[], object],
        on_success: Callable[[object], object],
    ) -> None:
        from download_manager.updater import UpdateActionTask

        window = self._window
        task = UpdateActionTask(action)
        window._update_tasks.add(task)

        def completed(result: object) -> None:
            window._update_tasks.discard(task)
            on_success(result)

        def failed(error: str) -> None:
            window._update_tasks.discard(task)
            logger.warning("Update action failed: %s", error)
            QMessageBox.warning(window, tr("update.available_title"), error)

        task.signals.completed.connect(completed)
        task.signals.failed.connect(failed)
        QThreadPool.globalInstance().start(task)

    def download_and_install_app(
        self,
        update_url: str,
        *,
        message_box_cls: type[QMessageBox] = QMessageBox,
        thread_pool_fn: Callable[[], QThreadPool] = QThreadPool.globalInstance,
    ) -> None:
        from download_manager import updater
        from download_manager.updater import UpdateActionTask

        window = self._window
        if not update_url:
            message_box_cls.warning(
                window,
                tr("update.available_title"),
                tr("updates.error", error="Missing installer URL"),
            )
            return

        def install() -> str:
            installer = updater.download_app_installer(window.manager, update_url)
            updater.launch_installer(installer)
            return installer

        task = UpdateActionTask(install)
        window._update_tasks.add(task)

        def completed(_installer: object) -> None:
            window._update_tasks.discard(task)
            message_box_cls.information(
                window, tr("update.available_title"), tr("updates.restart_required")
            )

        def failed(error: str) -> None:
            window._update_tasks.discard(task)
            logger.warning("Update action failed: %s", error)
            message_box_cls.warning(window, tr("update.available_title"), error)

        task.signals.completed.connect(completed)
        task.signals.failed.connect(failed)
        thread_pool_fn().start(task)

    def update_extractor(self, info: object) -> None:
        from download_manager import updater

        window = self._window
        url = str(getattr(info, "extractor_url", "") or "")
        version = str(getattr(info, "extractor_version", "") or "")

        if not url:
            QMessageBox.warning(
                window,
                tr("update.available_title"),
                tr("updates.error", error="Missing extractor update URL"),
            )
            return

        def install() -> object:
            return updater.install_extractor_update(url, version)

        def installed(_directory: object) -> None:
            window.database.set_setting("extractor_version", version)
            QMessageBox.information(
                window, tr("update.available_title"), tr("updates.extractor_updated")
            )

        self.start_update_action(install, installed)
