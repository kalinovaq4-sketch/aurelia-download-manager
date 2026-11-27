import sys
import tempfile
import unittest
from pathlib import Path

from download_manager.plugin_manager import PluginInterface, PluginManager, find_builtin_plugins
from download_manager.plugins.sample_plugin import SamplePlugin


class PluginManagerTests(unittest.TestCase):
    def test_optional_hooks_return_safe_defaults(self):
        plugin = PluginInterface()

        self.assertIsNone(plugin.get_settings_widget())
        self.assertEqual(plugin.get_menu_items(), [])
        self.assertEqual(plugin.get_metadata(), {})

    def test_loads_plugin_from_file(self):
        with tempfile.TemporaryDirectory() as directory:
            plugin_path = Path(directory) / "dynamic_plugin.py"
            plugin_path.write_text(
                "from download_manager.plugin_manager import PluginInterface\n"
                "class DynamicPlugin(PluginInterface):\n"
                "    name = 'dynamic'\n",
                encoding="utf-8",
            )
            manager = PluginManager(directory)

            try:
                manager._load_plugin_file(plugin_path)
                self.assertIsNotNone(manager.get_plugin("dynamic"))
            finally:
                sys.modules.pop("dynamic_plugin", None)

    def test_ignores_non_string_url_transform_results(self):
        manager = PluginManager()
        manager._hooks["process_url"] = [lambda url: 42]

        self.assertEqual(
            manager.process_urls("https://example.com/file"), "https://example.com/file"
        )

    def test_plugin_hook_lifecycle_and_sample_plugin(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = PluginManager(Path(directory) / "plugins")
            plugin = SamplePlugin()
            manager._register_plugin(plugin, "builtin")
            source = "https://example.com/file"
            target = Path(directory) / "download.bin"
            target.write_bytes(b"data")

            self.assertEqual(manager.process_urls(source), f"{source}?utm_source=aurelia")
            self.assertEqual(manager.run_post_process(str(target)), str(target))
            self.assertEqual(manager.get_plugins_by_hook("process_url"), [plugin])
            self.assertEqual(manager.run_hook("on_download_failed", source, "failure"), [])
            self.assertTrue(manager.disable_plugin("sample"))
            self.assertEqual(manager.process_urls(source), source)
            self.assertEqual(manager.get_plugins_by_hook("process_url"), [])
            self.assertTrue(manager.enable_plugin("sample"))
            self.assertFalse(manager.disable_plugin("missing"))
            self.assertFalse(manager.enable_plugin("missing"))
            self.assertEqual(manager.list_plugins()[0]["module_path"], "builtin")
            self.assertTrue(manager.create_plugins_directory().is_dir())

    def test_discovers_builtin_plugin_and_reports_builtin_names(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = PluginManager(Path(directory) / "plugins")

            discovered = manager.discover()

        self.assertTrue(any(plugin.name == "sample" for plugin in discovered))
        self.assertEqual(
            find_builtin_plugins(),
            ["download_manager.plugins.sample_plugin"],
        )


if __name__ == "__main__":
    unittest.main()
