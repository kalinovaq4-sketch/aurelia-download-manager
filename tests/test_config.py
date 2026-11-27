import importlib
import os
import tempfile
import unittest
from unittest.mock import Mock

from download_manager import config as config_module
from download_manager.config import (
    ensure_cookie_jar_path,
    ensure_download_directory,
    ensure_queue_path,
    parse_bandwidth_schedule,
    parse_custom_headers,
    parse_proxy_config,
    parse_rate_limit_domains,
)
from download_manager.config_manager import (
    DEFAULT_CONFIG,
    ConfigManager,
    get_config_value,
    load_config,
    save_config,
    set_config_value,
)


class ConfigTests(unittest.TestCase):
    def test_ensure_download_directory_creates_directory(self):
        with tempfile.TemporaryDirectory() as parent:
            target = os.path.join(parent, "downloads", "nested")
            result = ensure_download_directory(target)
            self.assertTrue(result.exists())
            self.assertTrue(result.is_dir())

    def test_ensure_queue_path_creates_parent(self):
        with tempfile.TemporaryDirectory() as parent:
            target = os.path.join(parent, "data", "queue.json")
            result = ensure_queue_path(target)
            self.assertTrue(result.parent.exists())

    def test_ensure_cookie_jar_path_creates_parent(self):
        with tempfile.TemporaryDirectory() as parent:
            target = os.path.join(parent, "cookies", "jar.sqlite")
            result = ensure_cookie_jar_path(target)
            self.assertTrue(result.parent.exists())

    def test_ensure_download_directory_defaults(self):
        result = ensure_download_directory()
        self.assertTrue(result.exists())

    def test_environment_variable_overrides_default_directory(self):
        # Restore rather than delete: conftest redirects this variable to a
        # sandbox, and dropping it outright would point the reloaded module back
        # at the developer's real Downloads folder for the rest of the session.
        previous = os.environ.get("DOWNLOAD_MANAGER_DIR")
        with tempfile.TemporaryDirectory() as parent:
            custom = os.path.join(parent, "custom_downloads")
            os.environ["DOWNLOAD_MANAGER_DIR"] = custom
            try:
                importlib.reload(config_module)
                result = config_module.ensure_download_directory()
                self.assertEqual(result.as_posix(), custom.replace("\\", "/"))
            finally:
                if previous is None:
                    del os.environ["DOWNLOAD_MANAGER_DIR"]
                else:
                    os.environ["DOWNLOAD_MANAGER_DIR"] = previous
                importlib.reload(config_module)

    def test_config_manager_does_not_mutate_shared_defaults(self):
        original_workers = DEFAULT_CONFIG["download"]["workers"]
        with tempfile.TemporaryDirectory() as directory:
            config_path = os.path.join(directory, "missing.yaml")
            manager = ConfigManager(config_path)
            manager.set("download.workers", 7)

            reloaded = load_config(config_path)

        self.assertEqual(DEFAULT_CONFIG["download"]["workers"], original_workers)
        self.assertEqual(reloaded["download"]["workers"], original_workers)

    def test_config_manager_round_trips_yaml_and_toml(self):
        config = {"download": {"workers": 6}, "appearance": {"theme": "light"}}
        with tempfile.TemporaryDirectory() as directory:
            for suffix in ("yaml", "toml"):
                with self.subTest(format=suffix):
                    path = os.path.join(directory, f"settings.{suffix}")
                    save_config(config, path)
                    loaded = load_config(path)
                    self.assertEqual(loaded["download"]["workers"], 6)
                    self.assertEqual(loaded["appearance"]["theme"], "light")
                    self.assertIn("network", loaded)

    def test_config_manager_watchers_and_sections(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = ConfigManager(os.path.join(directory, "missing.yaml"))
            watcher = Mock()
            manager.add_watcher(watcher)

            manager.set("download.workers", 9)
            manager.update_section("download", {"timeout": 15})

            self.assertEqual(manager.get("download.workers"), 9)
            self.assertEqual(manager.get_section("download")["timeout"], 15)
            self.assertEqual(watcher.call_count, 2)

            manager.remove_watcher(watcher)
            manager.set("download.workers", 10)
            self.assertEqual(watcher.call_count, 2)

    def test_dot_notation_helpers_and_invalid_section(self):
        config = {"download": {"workers": 4}}
        set_config_value(config, "network.proxy", "http://localhost")

        self.assertEqual(get_config_value(config, "network.proxy"), "http://localhost")
        self.assertEqual(get_config_value(config, "missing.value", "fallback"), "fallback")

        with tempfile.TemporaryDirectory() as directory:
            manager = ConfigManager(os.path.join(directory, "missing.yaml"))
            manager.config["malformed"] = "not a section"
            self.assertEqual(manager.get_section("malformed"), {})

    def test_unsupported_config_format_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "settings.json")
            with open(path, "w", encoding="utf-8") as config_file:
                config_file.write("{}")

            with self.assertRaises(ValueError):
                load_config(path)

    def test_network_and_schedule_parsers_handle_valid_and_invalid_parts(self):
        self.assertIsNone(parse_proxy_config(""))
        self.assertEqual(
            parse_proxy_config("HTTP=http://proxy:8080, https=http://secure-proxy"),
            {"http": "http://proxy:8080", "https": "http://secure-proxy"},
        )
        self.assertEqual(
            parse_proxy_config("http://proxy:8080"),
            {"http": "http://proxy:8080", "https": "http://proxy:8080"},
        )
        self.assertEqual(
            parse_rate_limit_domains("Example.com:12, invalid:nope, other:0"),
            {"example.com": 12, "other": 0},
        )
        self.assertEqual(
            parse_custom_headers(" X-Token : value ; invalid ; X-Other: a:b"),
            {"X-Token": "value", "X-Other": "a:b"},
        )
        self.assertEqual(
            parse_bandwidth_schedule("08:00-09:00=2; malformed; 10:00-11:00=-3; 12:00=bad"),
            [
                {"start": "08:00", "end": "09:00", "limit_bytes_per_sec": 2048},
                {"start": "10:00", "end": "11:00", "limit_bytes_per_sec": 0},
            ],
        )


if __name__ == "__main__":
    unittest.main()
