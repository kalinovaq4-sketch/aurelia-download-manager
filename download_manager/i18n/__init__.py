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

"""Internationalization (i18n) framework for Aurelia Download Manager."""

from __future__ import annotations

import json
import locale
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Language metadata; a locale is available only when its catalog is loaded.
SUPPORTED_LANGUAGES: dict[str, dict[str, str | bool]] = {
    "en": {"name": "English", "native_name": "English", "region": "US"},
    "es": {"name": "Spanish", "native_name": "Español", "region": "ES"},
    "fr": {"name": "French", "native_name": "Français", "region": "FR"},
    "de": {"name": "German", "native_name": "Deutsch", "region": "DE"},
    "zh": {"name": "Chinese (Simplified)", "native_name": "中文 (简体)", "region": "CN"},
    "zh_TW": {"name": "Chinese (Traditional)", "native_name": "中文 (繁體)", "region": "TW"},
    "ja": {"name": "Japanese", "native_name": "日本語", "region": "JP"},
    "ko": {"name": "Korean", "native_name": "한국어", "region": "KR"},
    "pt": {"name": "Portuguese", "native_name": "Português", "region": "BR"},
    "ru": {"name": "Russian", "native_name": "Русский", "region": "RU"},
    "it": {"name": "Italian", "native_name": "Italiano", "region": "IT"},
    "pl": {"name": "Polish", "native_name": "Polski", "region": "PL"},
    "tr": {"name": "Turkish", "native_name": "Türkçe", "region": "TR"},
    "ar": {"name": "Arabic", "native_name": "العربية", "region": "SA", "rtl": True},
    "he": {"name": "Hebrew", "native_name": "עברית", "region": "IL", "rtl": True},
    "hi": {"name": "Hindi", "native_name": "हिन्दी", "region": "IN"},
    "nl": {"name": "Dutch", "native_name": "Nederlands", "region": "NL"},
    "sv": {"name": "Swedish", "native_name": "Svenska", "region": "SE"},
    "da": {"name": "Danish", "native_name": "Dansk", "region": "DK"},
    "no": {"name": "Norwegian", "native_name": "Norsk", "region": "NO"},
    "fi": {"name": "Finnish", "native_name": "Suomi", "region": "FI"},
}

DEFAULT_LANGUAGE = "en"
FALLBACK_LANGUAGE = "en"
_READABLE_FALLBACKS = {
    "browser.module": "Browser",
    "filter.heading": "STATUS",
    "category.heading": "CATEGORIES",
    "button.open_dow": "Open Downloads Folder",
    "button.open_downloads_folder": "Open Downloads Folder",
    "status.error": "Error",
}


def _readable_fallback(key: str) -> str:
    if key in _READABLE_FALLBACKS:
        return _READABLE_FALLBACKS[key]
    if "{" in key:
        return key
    fallback_text = key.rsplit(".", 1)[-1].replace("_", " ").strip()
    return " ".join(word.capitalize() if word.islower() else word for word in fallback_text.split())


# Thread-local storage for current language
_local = threading.local()


class TranslationManager:
    """Manages translations and language switching."""

    def __init__(self, translations_dir: Path | None = None):
        from download_manager.resources import resource_path

        self.translations_dir = translations_dir or resource_path(
            "download_manager", "i18n", "translations"
        )
        self._translations: dict[str, dict[str, str]] = {}
        self._current_language = DEFAULT_LANGUAGE
        self._fallback_language = FALLBACK_LANGUAGE
        self._observers: list[Callable[[str], None]] = []
        self._lock = threading.RLock()
        self._load_all_translations()

    def _load_all_translations(self) -> None:
        """Load all translation files from the translations directory."""
        if not self.translations_dir.exists():
            logger.warning(f"Translations directory not found: {self.translations_dir}")
            return

        for lang_code in SUPPORTED_LANGUAGES:
            lang_file = self.translations_dir / f"{lang_code}.json"
            if lang_file.exists():
                try:
                    with lang_file.open("r", encoding="utf-8") as f:
                        catalog = json.load(f)
                    if not isinstance(catalog, dict) or not all(
                        isinstance(key, str) and isinstance(value, str)
                        for key, value in catalog.items()
                    ):
                        raise ValueError(
                            "translation catalog must map string keys to string values"
                        )
                    self._translations[lang_code] = catalog
                    logger.debug(f"Loaded translations for {lang_code}")
                except (ValueError, OSError) as e:
                    logger.error(f"Failed to load translations for {lang_code}: {e}")

    def get_supported_languages(self) -> dict[str, dict[str, str | bool]]:
        """Get languages with an available translation catalog."""
        return {
            language_code: SUPPORTED_LANGUAGES[language_code].copy()
            for language_code in self._translations
            if language_code in SUPPORTED_LANGUAGES
        }

    def get_current_language(self) -> str:
        """Get current language code."""
        return getattr(_local, "language", self._current_language)

    def set_language(self, language_code: str) -> bool:
        """Set current language for the calling thread."""
        with self._lock:
            if language_code not in self._translations:
                logger.warning(f"Unsupported language: {language_code}")
                return False

            _local.language = language_code
            self._current_language = language_code
            self._notify_observers(language_code)
            logger.info(f"Language changed to {language_code}")
            return True

    def set_global_language(self, language_code: str) -> bool:
        """Set global default language."""
        with self._lock:
            if language_code not in self._translations:
                return False
            self._current_language = language_code
            return True

    def get_fallback_language(self) -> str:
        """Get fallback language code."""
        return self._fallback_language

    def translate(self, key: str, **kwargs: Any) -> str:
        """Translate a key to current language with optional formatting."""
        lang = self.get_current_language()
        fallback = self._fallback_language

        # Try current language
        translation = self._translations.get(lang, {}).get(key)
        if translation is not None:
            return translation.format(**kwargs) if kwargs else translation

        # Try fallback language
        if lang != fallback:
            translation = self._translations.get(fallback, {}).get(key)
            if translation is not None:
                return translation.format(**kwargs) if kwargs else translation

        fallback_text = _readable_fallback(key)
        logger.debug(f"Missing translation for key: {key} (lang: {lang})")
        return fallback_text.format(**kwargs) if kwargs else fallback_text

    def translate_for_language(self, key: str, language_code: str, **kwargs: Any) -> str:
        """Translate a key for a specific language."""
        if language_code not in self._translations:
            language_code = self._fallback_language

        translation = self._translations.get(language_code, {}).get(key)
        if translation is not None:
            return translation.format(**kwargs) if kwargs else translation

        # Try fallback
        fallback = self._translations.get(self._fallback_language, {}).get(key)
        if fallback is not None:
            return fallback.format(**kwargs) if kwargs else fallback

        readable = _readable_fallback(key)
        return readable.format(**kwargs) if kwargs else readable

    def has_translation(self, key: str, language_code: str | None = None) -> bool:
        """Check if translation exists for key."""
        lang = language_code or self.get_current_language()
        return key in self._translations.get(lang, {})

    def add_observer(self, callback: Callable[[str], None]) -> None:
        """Add language change observer."""
        with self._lock:
            self._observers.append(callback)

    def remove_observer(self, callback: Callable[[str], None]) -> None:
        """Remove language change observer."""
        with self._lock:
            if callback in self._observers:
                self._observers.remove(callback)

    def _notify_observers(self, language_code: str) -> None:
        """Notify all observers of language change."""
        for callback in self._observers:
            try:
                callback(language_code)
            except Exception as e:
                logger.error(f"Observer notification failed: {e}")

    def reload_translations(self) -> None:
        """Reload all translation files."""
        with self._lock:
            self._translations.clear()
            self._load_all_translations()

    def get_language_info(self, language_code: str) -> dict[str, str | bool] | None:
        """Get language metadata."""
        return SUPPORTED_LANGUAGES.get(language_code)

    def is_rtl(self, language_code: str | None = None) -> bool:
        """Check if language is right-to-left."""
        lang = language_code or self.get_current_language()
        return SUPPORTED_LANGUAGES.get(lang, {}).get("rtl") is True

    def detect_system_language(self) -> str:
        """Detect system language from locale."""
        try:
            system_locale = locale.getdefaultlocale()[0]
            if system_locale:
                # Try exact match first
                if system_locale in self._translations:
                    return system_locale
                # Try language code only (e.g., en_US -> en)
                lang_code = system_locale.split("_")[0].lower()
                if lang_code in self._translations:
                    return lang_code
                # Try with region (e.g., zh_CN -> zh)
                if "_" in system_locale:
                    parts = system_locale.split("_")
                    combined = f"{parts[0].lower()}_{parts[1].upper()}"
                    if combined in self._translations:
                        return combined
        except Exception as e:
            logger.debug(f"Failed to detect system language: {e}")
        return DEFAULT_LANGUAGE


# Global translation manager instance
_translation_manager: TranslationManager | None = None
_manager_lock = threading.Lock()


def get_translation_manager() -> TranslationManager:
    """Get global translation manager instance."""
    global _translation_manager
    with _manager_lock:
        if _translation_manager is None:
            _translation_manager = TranslationManager()
        return _translation_manager


def set_translation_manager(manager: TranslationManager) -> None:
    """Set global translation manager instance."""
    global _translation_manager
    with _manager_lock:
        _translation_manager = manager


def tr(key: str, **kwargs: Any) -> str:
    """Convenience function for translation."""
    return get_translation_manager().translate(key, **kwargs)


def tr_lang(key: str, language_code: str, **kwargs: Any) -> str:
    """Convenience function for translation in specific language."""
    return get_translation_manager().translate_for_language(key, language_code, **kwargs)


def set_language(language_code: str) -> bool:
    """Convenience function to set current thread language."""
    return get_translation_manager().set_language(language_code)


def get_current_language() -> str:
    """Convenience function to get current language."""
    return get_translation_manager().get_current_language()


def get_supported_languages() -> dict[str, dict[str, str | bool]]:
    """Convenience function to get supported languages."""
    return get_translation_manager().get_supported_languages()


def detect_system_language() -> str:
    """Convenience function to detect system language."""
    return get_translation_manager().detect_system_language()


class I18nMixin:
    """Mixin class to add i18n support to any class."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._translation_manager = get_translation_manager()

    def tr(self, key: str, **kwargs: Any) -> str:
        """Translate using instance's translation manager."""
        return self._translation_manager.translate(key, **kwargs)

    def set_language(self, language_code: str) -> bool:
        """Set language for this instance's thread."""
        return self._translation_manager.set_language(language_code)
