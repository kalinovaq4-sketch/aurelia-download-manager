from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QUrl
from PySide6.QtMultimedia import QSoundEffect

from download_manager.resources import completion_sound_path

logger = logging.getLogger(__name__)


class CompletionSoundNotifier(QObject):
    """Play the short bundled completion sound without blocking the GUI.

    The multimedia effect is created lazily (only on first :meth:`play`) and the
    construction is wrapped in ``try/except`` so systems without an audio output
    device, or with a missing Qt multimedia backend, never crash at startup or
    when a download completes.  Once initialisation fails it is not retried.
    """

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._effect: QSoundEffect | None = None
        self._sound_available = True

    def _create_effect(self) -> QSoundEffect | None:
        try:
            effect = QSoundEffect(self)
            effect.setSource(QUrl.fromLocalFile(str(completion_sound_path())))
            effect.setLoopCount(1)
            effect.setVolume(0.28)
            if not effect.source().isValid():
                return None
            return effect
        except Exception:  # no audio device, missing backend, missing file, ...
            logger.debug("Completion sound unavailable; running without audio", exc_info=True)
            return None

    @property
    def effect(self) -> QSoundEffect | None:
        if self._effect is not None:
            return self._effect
        if not self._sound_available:
            return None
        effect = self._create_effect()
        if effect is None:
            self._sound_available = False
            return None
        self._effect = effect
        return effect

    def play(self) -> None:
        try:
            effect = self.effect
            if effect is not None and effect.source().isValid():
                effect.play()
        except Exception:  # Access violation or other crash on some Windows configs
            logger.debug("Completion sound playback failed; disabling audio", exc_info=True)
            self._sound_available = False
            self._effect = None

    def stop(self) -> None:
        try:
            effect = self._effect
            if effect is None:
                return
            effect.stop()
            effect.deleteLater()
            self._effect = None
        except Exception:
            logger.debug("Completion sound stop failed", exc_info=True)
            self._effect = None
