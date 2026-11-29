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

"""Coordinator for asynchronous URL/media probing, playlists, and confirmations."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, cast
from urllib.parse import urlencode, urlsplit

from PySide6.QtCore import QEasingCurve, QObject, QPropertyAnimation
from PySide6.QtWidgets import QGraphicsBlurEffect, QGraphicsEffect

from download_manager.categories import category_directory, category_for_url
from download_manager.download_manager import DownloadManager
from download_manager.filename import filename_from_url, sanitize_filename
from download_manager.i18n import tr
from download_manager.ui.format_dialog import FormatProbingDialog
from download_manager.ui.theme import scale

if TYPE_CHECKING:
    from download_manager.ui.main_window import DownloadWindow

logger = logging.getLogger(__name__)


class ProbeCoordinator(QObject):
    """Coordinates metadata/format probes, playlist picking, and confirmation dialogs."""

    def __init__(self, window: DownloadWindow) -> None:
        super().__init__(window)
        self._window = window

    @staticmethod
    def fallback_download_metadata(url: str, probe_error: str = "") -> dict[str, object]:
        return {
            "filename": filename_from_url(url),
            "size": 0,
            "content_type": "application/octet-stream",
            "resume_supported": None,
            "source_domain": urlsplit(url).hostname or "",
            "probe_error": probe_error,
        }

    @staticmethod
    def media_download_metadata(
        url: str,
        result: dict[str, object],
        formats: list[dict[str, object]],
        selector: str,
        convert_profile: str,
    ) -> dict[str, object]:
        del convert_profile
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

    def open_playlist_selection(
        self,
        url: str,
        scheduled_at: float,
        entries: list[dict[str, object]] | None,
        *,
        playlist_dialog_cls: type,
    ) -> None:
        window = self._window
        dialog = playlist_dialog_cls(url, window, entries=entries)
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
                Path(window.manager.output_dir)
                / "Aurelia Download Manager"
                / category
                / playlist_title
                / f"{entry_title}{'.mp3' if convert_profile else ''}"
            )
            window._queue_url(
                entry_url,
                scheduled_at,
                media_format,
                convert_profile,
                convert_quality,
                destination=destination,
                category=category,
            )

    def probe_then_confirm(
        self,
        url: str,
        scheduled_at: float,
        *,
        metadata_worker_cls: type,
    ) -> None:
        window = self._window
        if window._metadata_worker is not None:
            window.status_label.setText(tr("confirmation.probing"))
            return
        window._pending_confirmation = {
            "url": url,
            "scheduled_at": scheduled_at,
            "media_format": "",
            "convert_profile": "",
            "convert_quality": "",
        }
        worker = metadata_worker_cls(window.manager, url)
        window._metadata_worker = worker
        window._active_workers.append(worker)
        worker.finished.connect(lambda w=worker: window._discard_active_worker(w))
        worker.probed.connect(window._on_download_metadata_probed)
        worker.failed.connect(window._on_download_metadata_probe_failed)
        worker.finished.connect(window._clear_download_metadata_worker)
        window.status_label.setText(tr("confirmation.probing"))
        window.metadata_probe_indicator.show()
        worker.start()

    def show_download_confirmation(
        self,
        url: str,
        scheduled_at: float,
        metadata: dict[str, object],
        media_format: str,
        convert_profile: str,
        convert_quality: str,
        *,
        confirmation_dialog_cls: type,
        category_options: tuple[tuple[str, str], ...],
    ) -> None:
        window = self._window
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
        remembered_paths = window.config_manager.get("download.remembered_paths", {})
        remembered_directory = (
            remembered_paths.get(extension) if isinstance(remembered_paths, dict) else None
        )
        directory = Path(str(remembered_directory)).expanduser() if remembered_directory else None
        if directory is None or not directory.is_dir():
            directory = Path(window.manager.output_dir)
        metadata_size = metadata.get("size")
        total_size = int(metadata_size) if isinstance(metadata_size, int | float) else 0
        proceed, renamed_destination, allow_duplicate = window._duplicate_preflight(
            url, filename, total_size, category
        )
        if not proceed:
            return
        if allow_duplicate:
            renamed_path = Path(renamed_destination)
            filename = renamed_path.name
            directory = renamed_path.parent

        dialog = confirmation_dialog_cls(
            url=url,
            filename=filename,
            total_size=total_size,
            content_type=str(metadata.get("content_type") or "application/octet-stream"),
            resume_supported=cast(
                bool | None,
                metadata.get("resume_supported")
                if isinstance(metadata.get("resume_supported"), bool)
                else None,
            ),
            directory=directory,
            category=category,
            category_options=category_options,
            probe_error=str(metadata.get("probe_error") or ""),
            size_is_approximate=bool(metadata.get("size_is_approximate")),
            show_audio_quality=show_audio_quality,
            audio_quality=convert_quality or "192k",
            category_destination=remembered_directory is None and not allow_duplicate,
            parent=window,
        )

        central = window.centralWidget()
        if central is not None:
            effect = QGraphicsBlurEffect()
            effect.setBlurRadius(0)
            window._confirmation_blur_effect = effect
            central.setGraphicsEffect(effect)
            window._confirmation_blur_animation = QPropertyAnimation(effect, b"blurRadius", window)
            window._confirmation_blur_animation.setDuration(160)
            window._confirmation_blur_animation.setStartValue(0.0)
            window._confirmation_blur_animation.setEndValue(float(scale(7)))
            window._confirmation_blur_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            window._confirmation_blur_animation.start()
        try:
            accepted = dialog.exec() == confirmation_dialog_cls.DialogCode.Accepted
        finally:
            if window._confirmation_blur_animation is not None:
                window._confirmation_blur_animation.stop()
                window._confirmation_blur_animation = None
            if central is not None:
                central.setGraphicsEffect(cast(QGraphicsEffect, None))
            window._confirmation_blur_effect = None
        if not accepted:
            return

        selected_extension = Path(dialog.filename).suffix.lower() or extension
        if dialog.remember_path and selected_extension:
            paths = window.config_manager.get("download.remembered_paths", {})
            remembered = dict(paths) if isinstance(paths, dict) else {}
            remembered[selected_extension] = str(
                Path(dialog.directory_edit.text()).expanduser().resolve()
            )
            window.config_manager.set("download.remembered_paths", remembered)
            try:
                window.config_manager.save()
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
            == Path(window.manager.output_dir).expanduser().resolve()
        ):
            queue_destination = str(
                category_directory(dialog.directory_edit.text(), dialog.category)
            )
        else:
            queue_destination = dialog.destination
        window._queue_url(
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

    def probe_then_queue(
        self,
        url: str,
        scheduled_at: float,
        *,
        probe_worker_cls: type,
    ) -> None:
        window = self._window
        window._probe_request_id = int(window._probe_request_id) + 1
        request_id = str(window._probe_request_id)
        worker = probe_worker_cls(window.manager, url, request_id)
        window._probe_workers[request_id] = worker
        window._active_workers.append(worker)
        worker.finished.connect(lambda w=worker: window._discard_active_worker(w))
        window._probe_worker = worker
        window._probe_url = url
        window._probe_scheduled_at = scheduled_at
        window._probe_dismissed = False

        window._close_probing_dialog()
        window._probing_dialog = FormatProbingDialog(window)
        window._probing_dialog.cancelled.connect(window._on_probe_dismissed)
        window._probing_dialog.show()
        window.status_label.setText(tr("format.probing"))

        worker.probed.connect(window._on_formats_probed)
        worker.failed.connect(window._on_formats_failed)
        worker.finished.connect(window._clear_probing_ui)
        worker.start()

    def on_formats_probed(
        self,
        url: str,
        request_id: str | int,
        result: dict[str, object],
        *,
        picker_dialog_cls: type,
    ) -> None:
        window = self._window
        if str(request_id) != str(window._probe_request_id) or url != window._probe_url:
            return
        if not isinstance(result, dict):
            result = {}
        formats = list(cast(list[dict[str, object]], result.get("formats") or []))
        title = str(result.get("title") or tr("format.title"))

        if window._probe_dismissed or not formats:
            metadata = window._media_download_metadata(url, result, formats, "", "")
            window._show_download_confirmation(url, window._probe_scheduled_at, metadata, "", "", "")
            return

        has_video = any(
            bool(choice.get("has_video")) for choice in formats if isinstance(choice, dict)
        )
        dialog = picker_dialog_cls(title, formats, window, has_video=has_video)
        if dialog.exec() == picker_dialog_cls.DialogCode.Accepted:
            media_format = dialog.selected_selector()
            convert_profile = dialog.selected_target()
            convert_quality = dialog.selected_quality()
            metadata = window._media_download_metadata(
                url, result, formats, media_format, convert_profile
            )
            window._show_download_confirmation(
                url,
                window._probe_scheduled_at,
                metadata,
                media_format,
                convert_profile,
                convert_quality,
            )
        else:
            window.status_label.setText(tr("format.cancelled"))

    def on_formats_failed(self, url: str, request_id: str | int, error: str) -> None:
        window = self._window
        if str(request_id) != str(window._probe_request_id) or url != window._probe_url:
            return
        if not window._probe_dismissed:
            window.status_label.setText(tr("format.probe_failed", error=error))
        metadata = window._fallback_download_metadata(url, error)
        metadata["filename"] = sanitize_filename(f"{Path(filename_from_url(url)).stem}.mp4")
        metadata["content_type"] = "video/mp4"
        window._show_download_confirmation(url, window._probe_scheduled_at, metadata, "", "", "")
