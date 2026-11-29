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

from __future__ import annotations

import logging
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import tomllib as tomli

    import tomli_w
    import yaml

logger = logging.getLogger(__name__)

try:
    import yaml

    HAS_YAML = True
except ImportError:
    HAS_YAML = False

try:
    import tomllib as tomli  # type: ignore[import-not-found]

    import tomli_w

    HAS_TOML = True
except ImportError:
    HAS_TOML = False


DEFAULT_CONFIG = {
    "download": {
        "output_directory": "~/Downloads",
        "workers": 256,
        "timeout": 300,
        "chunk_size": 16777216,
        "concat_buffer": 67108864,
        "max_speed": 0,
        "verify_ssl": True,
        "follow_redirects": True,
        "max_redirects": 20,
        "user_agent": "AureliaDownloadManager/1.0",
        "checksum_algorithm": "sha256",
        "duplicate_detection": True,
    },
    "network": {
        "proxy": "",
        "proxy_auth": "",
        "rate_limit_domains": "",
        "max_concurrent_downloads": 1024,
        "custom_headers": "",
        "bandwidth_schedule": "",
    },
    "media": {
        "watermark_removal": False,
        "watermark_position": "bottom-right",
        "watermark_ratio": 0.20,
    },
    "storage": {
        "queue_path": "~/.download_manager/queue.json",
        "cookie_jar": "~/.download_manager/cookies.sqlite",
        "config_path": "~/.download_manager/config.yaml",
    },
    "features": {
        "auto_start": False,
        "auto_start_downloads": False,
        "auto_resume_incomplete": False,
        "smart_queue": True,
        "clipboard_monitor": False,
        "minimize_to_tray": True,
        "close_to_tray": False,
        "show_notifications": True,
        "auto_open_folder": False,
    },
    "appearance": {
        "theme": "light",
        "language": "en",
    },
    "webhooks": [],
    "scheduled_downloads": [],
    "eula_accepted": False,
    "eula_version": "1.0",
}


def expand_path(path: str) -> str:
    """Expand ~ and environment variables in path."""
    return str(Path(path).expanduser())


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load configuration from YAML or TOML file."""
    if path is None:
        path = Path("~/.download_manager/config.yaml").expanduser()
    path = Path(path)

    if not path.exists():
        logger.debug("Config file not found: %s, using defaults", path)
        return deepcopy(DEFAULT_CONFIG)

    content = path.read_text(encoding="utf-8")
    if path.suffix.lower() in {".yaml", ".yml"}:
        if not HAS_YAML:
            raise RuntimeError("PyYAML required for YAML config. Install with: pip install pyyaml")

        config = yaml.safe_load(content)
    elif path.suffix.lower() == ".toml":
        if not HAS_TOML:
            raise RuntimeError(
                "tomli required for TOML config. Install with: pip install tomli tomli-w"
            )

        config = tomli.loads(content)
    else:
        raise ValueError(f"Unsupported config format: {path.suffix}")

    # Merge with defaults
    result = deepcopy(DEFAULT_CONFIG)
    _deep_merge(result, config)
    return result


def save_config(config: dict[str, Any], path: str | Path) -> str:
    """Save configuration to YAML or TOML file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if path.suffix.lower() in {".yaml", ".yml"}:
        if not HAS_YAML:
            raise RuntimeError("PyYAML required for YAML config. Install with: pip install pyyaml")
        import yaml

        content = yaml.dump(config, default_flow_style=False, sort_keys=False)
    elif path.suffix.lower() == ".toml":
        if not HAS_TOML:
            raise RuntimeError(
                "tomli-w required for TOML config. Install with: pip install tomli-w"
            )

        content = tomli_w.dumps(config)
    else:
        raise ValueError(f"Unsupported config format: {path.suffix}")

    path.write_text(content, encoding="utf-8")
    logger.info("Configuration saved to %s", path)
    return str(path)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> None:
    """Deep merge override into base."""
    for key, value in override.items():
        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value


def get_config_value(config: dict[str, Any], key: str, default: Any = None) -> Any:
    """Get a config value using dot notation (e.g., 'download.workers')."""
    parts = key.split(".")
    current: Any = config
    for part in parts:
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return default
    return current


def set_config_value(config: dict[str, Any], key: str, value: Any) -> None:
    """Set a config value using dot notation."""
    parts = key.split(".")
    current = config
    for part in parts[:-1]:
        if part not in current:
            current[part] = {}
        current = current[part]
    current[parts[-1]] = value


class ConfigManager:
    """Manages application configuration with file watching."""

    def __init__(self, config_path: str | Path | None = None):
        self.config_path = (
            Path(config_path)
            if config_path
            else Path("~/.download_manager/config.yaml").expanduser()
        )
        self.config = load_config(self.config_path)
        self._watchers: list[Callable[[dict[str, Any]], None]] = []

    def get(self, key: str, default: Any = None) -> Any:
        return get_config_value(self.config, key, default)

    def set(self, key: str, value: Any) -> None:
        set_config_value(self.config, key, value)
        self._notify()

    def save(self) -> str:
        return save_config(self.config, self.config_path)

    def reload(self) -> None:
        self.config = load_config(self.config_path)
        self._notify()

    def add_watcher(self, callback: Callable[[dict[str, Any]], None]) -> None:
        self._watchers.append(callback)

    def remove_watcher(self, callback: Callable[[dict[str, Any]], None]) -> None:
        if callback in self._watchers:
            self._watchers.remove(callback)

    def _notify(self) -> None:
        for watcher in self._watchers:
            try:
                watcher(self.config)
            except Exception as exc:
                logger.warning("Config watcher failed: %s", exc)

    def get_section(self, section: str) -> dict[str, Any]:
        section_config = self.config.get(section, {})
        if not isinstance(section_config, dict):
            return {}
        return section_config.copy()

    def update_section(self, section: str, values: dict[str, Any]) -> None:
        if section not in self.config:
            self.config[section] = {}
        self.config[section].update(values)
        self._notify()
