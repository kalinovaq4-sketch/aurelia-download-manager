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

import importlib
import importlib.util
import inspect
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_PLUGINS_DIR = Path.home() / ".download_manager" / "plugins"


@dataclass
class PluginInfo:
    """Information about a loaded plugin."""

    name: str
    version: str
    description: str
    author: str
    module_path: str
    enabled: bool = True
    error: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


class PluginInterface:
    """Base class for all plugins.

    Plugins extend the download manager's functionality by implementing
    one or more lifecycle hooks. See :class:`PluginManager` for the
    available hook points.
    """

    name: str = "unnamed"
    version: str = "0.1.0"
    description: str = ""
    author: str = ""

    def on_download_started(self, url: str, destination: str) -> None:
        """Called when a download starts."""

    def on_download_progress(self, url: str, downloaded: int, total: int, speed: float) -> None:
        """Called during download progress updates."""

    def on_download_completed(self, url: str, destination: str, size: int) -> None:
        """Called when a download completes successfully."""

    def on_download_failed(self, url: str, error: str) -> None:
        """Called when a download fails."""

    def on_download_paused(self, url: str) -> None:
        """Called when a download is paused."""

    def on_download_resumed(self, url: str) -> None:
        """Called when a download is resumed."""

    def process_url(self, url: str) -> str | None:
        """Transform a URL before download. Return None to keep original."""

    def post_process(self, file_path: str) -> str | None:
        """Post-process a downloaded file. Return new path or None."""

    def get_settings_widget(self) -> Any:
        """Return a settings widget for this plugin. Return None if not needed."""
        return None

    def get_menu_items(self) -> list[tuple[str, Callable[..., Any]]]:
        """Return additional menu items this plugin provides."""
        return []

    def get_metadata(self) -> dict[str, Any]:
        """Return additional metadata for display."""
        return {}


class PluginManager:
    """Discovers and manages download manager plugins."""

    def __init__(self, plugins_dir: str | Path | None = None):
        self.plugins_dir = Path(plugins_dir) if plugins_dir else DEFAULT_PLUGINS_DIR
        self.plugins: list[PluginInfo] = []
        self._instances: dict[str, PluginInterface] = {}
        self._hooks: dict[str, list[Callable[..., Any]]] = {}

    def discover(self, additional_paths: list[str | Path] | None = None) -> list[PluginInfo]:
        """Discover plugins from the plugins directory and additional paths."""
        search_paths = [self.plugins_dir]
        if additional_paths:
            search_paths.extend(Path(p) for p in additional_paths)
        from .resources import resource_path

        search_paths.append(resource_path("download_manager", "plugins"))
        search_paths.append(Path(sys.prefix) / "download_manager_plugins")

        for search_path in search_paths:
            if not search_path.exists():
                continue
            for plugin_file in search_path.glob("*.py"):
                if plugin_file.name.startswith("_"):
                    continue
                self._load_plugin_file(plugin_file)

            for plugin_dir in search_path.glob("*"):
                if not plugin_dir.is_dir() or plugin_dir.name.startswith("_"):
                    continue
                init_file = plugin_dir / "__init__.py"
                if init_file.exists():
                    self._load_plugin_module(f"download_manager.plugins.{plugin_dir.name}")

        return list(self.plugins)

    def _load_plugin_file(self, file_path: Path) -> None:
        module_name = file_path.stem
        try:
            spec = importlib.util.spec_from_file_location(module_name, file_path)
            if spec is None or spec.loader is None:
                return
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
            self._scan_module(module, module_name)
        except Exception as exc:
            logger.warning("Failed to load plugin %s: %s", file_path, exc)

    def _load_plugin_module(self, module_name: str) -> None:
        try:
            module = importlib.import_module(module_name)
            self._scan_module(module, module_name)
        except ImportError as exc:
            logger.warning("Failed to import plugin module %s: %s", module_name, exc)

    def _scan_module(self, module: Any, module_name: str) -> None:
        for attr_name in dir(module):
            attr = getattr(module, attr_name)
            if (
                inspect.isclass(attr)
                and issubclass(attr, PluginInterface)
                and attr is not PluginInterface
            ):
                try:
                    instance = attr()
                    self._register_plugin(instance, module_name)
                except TypeError as exc:
                    logger.warning("Cannot instantiate plugin %s: %s", attr_name, exc)

    def _register_plugin(self, plugin: PluginInterface, module_path: str) -> None:
        info = PluginInfo(
            name=plugin.name,
            version=plugin.version,
            description=plugin.description,
            author=plugin.author,
            module_path=module_path,
        )
        existing = next((p for p in self.plugins if p.name == plugin.name), None)
        if existing:
            existing.error = ""
            existing.enabled = True
            self._instances[plugin.name] = plugin
        else:
            self.plugins.append(info)
            self._instances[plugin.name] = plugin

        self._register_hooks(plugin)
        logger.info("Loaded plugin: %s v%s by %s", plugin.name, plugin.version, plugin.author)

    def _register_hooks(self, plugin: PluginInterface) -> None:
        for method_name in dir(plugin):
            if not (
                method_name.startswith("on_") or method_name in {"process_url", "post_process"}
            ):
                continue
            method = getattr(plugin, method_name)
            if callable(method):
                self._hooks.setdefault(method_name, []).append(method)

    def enable_plugin(self, name: str) -> bool:
        for plugin_info in self.plugins:
            if plugin_info.name == name:
                plugin_info.enabled = True
                return True
        return False

    def disable_plugin(self, name: str) -> bool:
        for plugin_info in self.plugins:
            if plugin_info.name == name:
                plugin_info.enabled = False
                return True
        return False

    def get_plugin(self, name: str) -> PluginInterface | None:
        return self._instances.get(name)

    def get_plugins_by_hook(self, hook_name: str) -> list[PluginInterface]:
        result = []
        for name, instance in self._instances.items():
            plugin_info = next(p for p in self.plugins if p.name == name)
            if plugin_info.enabled:
                hook = getattr(instance, hook_name, None)
                if hook is not None:
                    result.append(instance)
        return result

    def run_hook(self, hook_name: str, *args: Any, **kwargs: Any) -> list[Any]:
        results = []
        for hook in self._hooks.get(hook_name, []):
            plugin_name = getattr(hook, "__self__", None)
            if plugin_name:
                plugin_info = next(
                    (p for p in self.plugins if p.name == getattr(plugin_name, "name", "")),
                    None,
                )
                if plugin_info and not plugin_info.enabled:
                    continue
            try:
                result = hook(*args, **kwargs)
                if result is not None:
                    results.append(result)
            except Exception as exc:
                logger.warning("Plugin hook %s failed: %s", hook_name, exc)
        return results

    def process_urls(self, url: str) -> str:
        """Run process_url hooks on a URL and return the (possibly transformed) URL."""
        for hook in self._hooks.get("process_url", []):
            plugin = getattr(hook, "__self__", None)
            if plugin:
                plugin_info = next(
                    (p for p in self.plugins if p.name == getattr(plugin, "name", "")),
                    None,
                )
                if plugin_info and not plugin_info.enabled:
                    continue
            try:
                result = hook(url)
                if isinstance(result, str):
                    return result
            except Exception as exc:
                logger.warning("Plugin process_url hook failed: %s", exc)
        return url

    def run_post_process(self, file_path: str) -> str:
        """Run post_process hooks on a downloaded file."""
        result_path = file_path
        for hook in self._hooks.get("post_process", []):
            plugin = getattr(hook, "__self__", None)
            if plugin:
                plugin_info = next(
                    (p for p in self.plugins if p.name == getattr(plugin, "name", "")),
                    None,
                )
                if plugin_info and not plugin_info.enabled:
                    continue
            try:
                new_path = hook(result_path)
                if new_path is not None:
                    result_path = new_path
            except Exception as exc:
                logger.warning("Plugin post_process hook failed: %s", exc)
        return result_path

    def list_plugins(self) -> list[dict[str, Any]]:
        return [
            {
                "name": p.name,
                "version": p.version,
                "description": p.description,
                "author": p.author,
                "enabled": p.enabled,
                "error": p.error,
                "module_path": p.module_path,
            }
            for p in self.plugins
        ]

    def create_plugins_directory(self) -> Path:
        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        return self.plugins_dir


def find_builtin_plugins() -> list[str]:
    """Return list of built-in plugin module names."""
    return [
        "download_manager.plugins.sample_plugin",
    ]
