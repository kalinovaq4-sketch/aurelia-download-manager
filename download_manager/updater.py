from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Signal

from download_manager.__version__ import __version__


@dataclass(frozen=True)
class UpdateInfo:
    app_version: str = ""
    app_url: str = ""
    release_notes: str = ""
    extractor_version: str = ""
    extractor_url: str = ""


def compare_versions(left: str, right: str) -> int:
    def parts(value: str) -> tuple[int, ...]:
        result = []
        for item in str(value).strip().lstrip("v").split("."):
            digits = "".join(char for char in item if char.isdigit())
            result.append(int(digits) if digits else 0)
        return tuple(result)

    a, b = parts(left), parts(right)
    length = max(len(a), len(b))
    a += (0,) * (length - len(a))
    b += (0,) * (length - len(b))
    return (a > b) - (a < b)


def fetch_update_info(
    timeout: float = 10.0,
    endpoint: str = "https://aditsoftcare.com/aurelia/updates.json",
) -> UpdateInfo:
    urls = [endpoint, "https://aditsoftcare.com/"]
    last_error: Exception | None = None
    for url in urls:
        request = urllib.request.Request(
            url,
            headers={"User-Agent": f"AureliaDownloadManager/{__version__}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
                content_type = str(response.headers.get("Content-Type", "")).lower()
                if "json" in content_type or raw.lstrip().startswith((b"{", b"[")):
                    data = json.loads(raw.decode("utf-8", "replace"))
                    if isinstance(data, dict):
                        app_value = data.get("app")
                        app = app_value if isinstance(app_value, dict) else {}
                        extractor_value = data.get("extractor")
                        extractor = extractor_value if isinstance(extractor_value, dict) else {}
                        return UpdateInfo(
                            app_version=str(app.get("version") or data.get("app_version") or ""),
                            app_url=str(app.get("url") or data.get("app_url") or ""),
                            release_notes=str(app.get("notes") or data.get("release_notes") or ""),
                            extractor_version=str(
                                extractor.get("version") or data.get("extractor_version") or ""
                            ),
                            extractor_url=str(
                                extractor.get("url") or data.get("extractor_url") or ""
                            ),
                        )
                text = raw.decode("utf-8", "replace")
                import re

                app_match = re.search(r'["\']app_version["\']\s*[:=]\s*["\']([^"\']+)', text)
                extractor_match = re.search(
                    r'["\']extractor_version["\']\s*[:=]\s*["\']([^"\']+)', text
                )
                if app_match or extractor_match:
                    return UpdateInfo(
                        app_version=app_match.group(1) if app_match else "",
                        extractor_version=(extractor_match.group(1) if extractor_match else ""),
                    )
        except Exception as exc:
            last_error = exc
    if last_error is not None:
        raise last_error
    raise RuntimeError("Update endpoint returned no version information")


class UpdateSignals(QObject):
    checked = Signal(object)
    failed = Signal(str)


class UpdateCheckerTask(QRunnable):
    def __init__(self, timeout: float = 10.0) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self.timeout = timeout
        self.signals = UpdateSignals()

    def run(self) -> None:
        try:
            self.signals.checked.emit(fetch_update_info(timeout=self.timeout))
        except Exception as exc:
            self.signals.failed.emit(str(exc))


UpdateChecker = UpdateCheckerTask


class UpdateActionSignals(QObject):
    completed = Signal(object)
    failed = Signal(str)


class UpdateActionTask(QRunnable):
    def __init__(self, action: Callable[[], object]) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self.action = action
        self.signals = UpdateActionSignals()

    def run(self) -> None:
        try:
            self.signals.completed.emit(self.action())
        except Exception as exc:
            self.signals.failed.emit(str(exc))


def check_for_updates(timeout: float = 10.0) -> UpdateInfo:
    return fetch_update_info(timeout=timeout)


def extractor_plugin_dir() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
    return base / "AureliaDownloadManager" / "plugins"


def prioritize_extractor_plugins() -> Path:
    directory = extractor_plugin_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = str(directory)
    if path not in sys.path:
        sys.path.insert(0, path)
    return directory


def installed_extractor_version() -> str:
    marker = extractor_plugin_dir() / "extractor_version.txt"
    try:
        return marker.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def install_extractor_update(update_url: str, target_version: str = "") -> Path:
    directory = prioritize_extractor_plugins()
    _require_https_url(update_url)

    with tempfile.TemporaryDirectory(prefix="aurelia-extractor-") as tmp:
        archive = Path(tmp) / "extractor-update.zip"
        staging = Path(tmp) / "staging"
        staging.mkdir()
        request = urllib.request.Request(
            update_url,
            headers={"User-Agent": f"AureliaDownloadManager/{__version__}"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            archive.write_bytes(response.read())

        with zipfile.ZipFile(archive) as bundle:
            entries = bundle.infolist()
            if not entries or sum(entry.file_size for entry in entries) > 100 * 1024 * 1024:
                raise ValueError("Extractor update archive is empty or too large")
            for entry in entries:
                member = Path(entry.filename)
                if (
                    member.is_absolute()
                    or ".." in member.parts
                    or not entry.filename
                    or stat.S_ISLNK(entry.external_attr >> 16)
                ):
                    raise ValueError("Extractor update archive contains an unsafe path")
                target = (staging / member).resolve()
                if not target.is_relative_to(staging.resolve()):
                    raise ValueError("Extractor update archive contains an unsafe path")
                if entry.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(entry) as source_file, target.open("wb") as destination:
                    shutil.copyfileobj(source_file, destination)

        installed_files = [path for path in staging.rglob("*") if path.is_file()]
        if not installed_files:
            raise ValueError("Extractor update archive contains no files")
        for source_path in installed_files:
            target = directory / source_path.relative_to(staging)
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(source_path, target)

    marker = directory / "extractor_version.txt"
    marker_tmp = marker.with_suffix(".txt.tmp")
    marker_tmp.write_text(target_version, encoding="utf-8")
    os.replace(marker_tmp, marker)
    return directory


def _require_https_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(str(url or ""))
    if parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username:
        raise ValueError("Update URL must be a valid HTTPS URL")
    return url


def download_app_installer(download_manager: object, update_url: str) -> str:
    _require_https_url(update_url)
    download = getattr(download_manager, "download", None)
    if not callable(download):
        raise TypeError("Aurelia download engine is required to download the installer")
    downloads = Path.home() / "Downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    target = downloads / "AureliaDownloadManager_Setup.exe"
    return str(download(update_url, destination=str(target)))


def launch_installer(installer: str | Path) -> None:
    path = Path(installer)
    if not path.is_file():
        raise FileNotFoundError(str(path))
    if os.name == "nt":
        os.startfile(str(path))
    else:
        opener = shutil.which("xdg-open")
        if opener:
            subprocess.Popen([opener, str(path)], start_new_session=True)
