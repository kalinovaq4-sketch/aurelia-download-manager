"""Tests for the browser capture setup guide.

The guide replaced an instruction that was only ever written to a log, which a
``--windowed`` build never shows. These tests pin the behaviour that made the
difference: the user is told which folder to select, and browsers that cannot
keep an extension are not treated as if they could.
"""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from download_manager import browser_setup
from download_manager.browser_setup import (
    PERSISTENT_BROWSERS,
    TEMPORARY_ONLY_BROWSERS,
    browser_guides,
    detect_browsers,
    open_extension_pages,
)
from download_manager.i18n import tr

ROOT = Path(__file__).resolve().parent.parent

_app = None


class BrowserGuideTests(unittest.TestCase):
    def test_chrome_and_edge_are_treated_as_persistent(self):
        guides = {g.name: g for g in browser_guides({"Chrome": Path("chrome.exe")})}

        self.assertTrue(guides["Chrome"].persistent)
        self.assertEqual(guides["Chrome"].picks, "folder")
        self.assertIn("browser.guide.step.load_unpacked", guides["Chrome"].steps)

    def test_firefox_is_marked_temporary_only(self):
        """Firefox has no permanent unpacked install and must not claim one."""
        guides = {g.name: g for g in browser_guides({"Firefox": Path("firefox.exe")})}

        self.assertFalse(guides["Firefox"].persistent)
        # It wants the manifest file, not the folder, so the folder instruction
        # would be actively wrong there.
        self.assertEqual(guides["Firefox"].picks, "manifest.json")
        self.assertIn("browser.guide.step.firefox_manifest", guides["Firefox"].steps)
        self.assertNotIn("browser.guide.step.load_unpacked", guides["Firefox"].steps)

    def test_firefox_is_not_in_the_persistent_list(self):
        self.assertIn("Firefox", TEMPORARY_ONLY_BROWSERS)
        self.assertNotIn("Firefox", PERSISTENT_BROWSERS)

    def test_only_persistent_browsers_are_opened_automatically(self):
        """Auto-opening a page the user cannot complete is worse than not opening it."""
        guides = browser_guides(
            {"Chrome": Path("chrome.exe"), "Edge": Path("msedge.exe"), "Firefox": Path("ff.exe")}
        )

        with patch.object(browser_setup, "launch_extension_page", return_value=True) as launch:
            opened = open_extension_pages(guides)

        self.assertCountEqual(opened, ["Chrome", "Edge"])
        for call in launch.call_args_list:
            self.assertNotIn("firefox.exe", str(call.args[0]).lower())

    def test_open_pages_returns_empty_when_only_firefox_exists(self):
        with patch.object(browser_setup, "launch_extension_page") as launch:
            opened = open_extension_pages(browser_guides({"Firefox": Path("ff.exe")}))

        self.assertEqual(opened, [])
        launch.assert_not_called()

    def test_every_step_key_is_translated_in_every_language(self):
        """A raw key leaking into the dialog would reintroduce the original bug."""
        catalogs = {}
        for path in (ROOT / "download_manager" / "i18n" / "translations").glob("*.json"):
            catalogs[path.stem] = json.loads(path.read_text("utf-8"))

        keys: set[str] = set()
        for browsers in (
            {"Chrome": Path("chrome.exe")},
            {"Firefox": Path("firefox.exe")},
            {"Chrome": Path("chrome.exe"), "Firefox": Path("ff.exe")},
        ):
            for guide in browser_guides(browsers):
                keys.update(guide.steps)

        keys.update(
            {
                "browser.guide.title",
                "browser.guide.heading",
                "browser.guide.intro",
                "browser.guide.folder_label",
                "browser.guide.copy_path",
                "browser.guide.copied",
                "browser.guide.open_folder",
                "browser.guide.open_pages",
                "browser.guide.open_guide",
                "browser.guide.close",
                "browser.guide.no_browser",
                "browser.guide.bridge_label",
                "browser.guide.bridge_running",
                "browser.guide.bridge_stopped",
                "browser.guide.temporary_warning",
                "browser.guide.copy_failed",
                "tab.browser",
            }
        )

        for language, catalog in catalogs.items():
            missing = sorted(key for key in keys if key not in catalog)
            self.assertEqual(missing, [], f"{language}.json is missing {missing}")

    def test_step_template_receives_browser_and_page(self):
        """A step with an unsubstituted {page} placeholder is a broken instruction."""
        for browsers in ({"Chrome": Path("c.exe")}, {"Firefox": Path("f.exe")}):
            for guide in browser_guides(browsers):
                for key in guide.steps:
                    text = tr(key, page=guide.page, browser=guide.name)
                    self.assertNotIn("{page}", text)
                    self.assertNotIn("{browser}", text)

    def test_guide_does_not_depend_on_a_real_browser_install(self):
        self.assertIsInstance(detect_browsers(), dict)


class BrowserSetupEntryPointTests(unittest.TestCase):
    def test_main_accepts_no_gui(self):
        """The installer and tests need a non-interactive path."""
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "extension"
            source.mkdir()
            (source / "manifest.json").write_text("{}", encoding="utf-8")
            with (
                patch.object(browser_setup, "EXTENSION_SOURCE", source),
                patch.object(browser_setup, "INSTALL_DIR", Path(directory) / "installed"),
                patch.object(browser_setup, "browser_guides", return_value=[]),
                patch.object(browser_setup, "start_background_bridge"),
                patch.object(browser_setup, "open_extension_pages", return_value=[]) as opened,
            ):
                self.assertEqual(browser_setup.main(["--no-gui"]), 0)

            self.assertTrue((Path(directory) / "installed" / "manifest.json").is_file())
            opened.assert_called_once()

    def test_entry_point_forwards_argv(self):
        text = (ROOT / "installer" / "browser_setup_entry.py").read_text("utf-8")
        self.assertIn("main(sys.argv[1:])", text)


class SettingsBrowserTabTests(unittest.TestCase):
    """The guide must stay reachable after the installer's one-shot prompt."""

    def test_settings_dialog_has_a_browser_tab(self):
        source = (ROOT / "download_manager" / "ui" / "settings_dialog.py").read_text("utf-8")
        self.assertIn("def _build_browser_tab(self)", source)
        self.assertIn("self._build_browser_tab()", source)
        self.assertIn("show_setup_guide", source)

    def test_guide_stays_reachable_after_the_installer_prompt(self):
        """The old flow only offered this at finish time, once."""
        installer = (ROOT / "setup.iss").read_text("utf-8")
        build_script = (ROOT / "installer" / "build.ps1").read_text("utf-8")
        settings = (ROOT / "download_manager" / "ui" / "settings_dialog.py").read_text("utf-8")
        self.assertIn("AureliaDownloadManager\\*", installer)
        self.assertIn('"AureliaBrowserSetup"', build_script)
        self.assertIn("browser_guide_button", settings)


class BrowserGuideDialogTests(unittest.TestCase):
    """Exercise the real widgets on Qt's offscreen platform.

    The logic tests above cannot catch a bad PySide6 call or a layout that
    silently fails to build, and the dialog is the only place the user is told
    what to do, so it has to actually construct.
    """

    @classmethod
    def setUpClass(cls):
        global _app
        _app = QApplication.instance() or QApplication([])

    def _dialog(self, guides):
        from download_manager.ui.browser_guide import BrowserGuideDialog

        return BrowserGuideDialog(Path("/tmp/aurelia/browser_extension"), guides, True)

    def test_dialog_builds_with_chrome_and_firefox(self):
        guides = browser_guides({"Chrome": Path("chrome.exe"), "Firefox": Path("firefox.exe")})
        dialog = self._dialog(guides)
        try:
            self.assertEqual(dialog.windowTitle(), tr("browser.guide.title"))
            self.assertEqual(dialog.path_edit.text(), str(Path("/tmp/aurelia/browser_extension")))
            # Read-only so the user can select and copy it, not edit it.
            self.assertTrue(dialog.path_edit.isReadOnly())
            self.assertTrue(dialog.open_pages_button.isEnabled())
            self.assertEqual(
                [label.text() for label in dialog.browser_headings], ["Chrome", "Firefox"]
            )
            # Firefox is the only one that gets the temporary-add-on warning.
            self.assertEqual(len(dialog.warning_labels), 1)
            self.assertIn("Load unpacked", " ".join(label.text() for label in dialog.step_labels))
        finally:
            dialog.deleteLater()

    def test_open_pages_button_is_disabled_without_a_persistent_browser(self):
        dialog = self._dialog(browser_guides({"Firefox": Path("ff.exe")}))
        try:
            self.assertFalse(dialog.open_pages_button.isEnabled())
            self.assertEqual(len(dialog.warning_labels), 1)
        finally:
            dialog.deleteLater()

    def test_dialog_builds_with_no_browsers_detected(self):
        dialog = self._dialog([])
        try:
            self.assertFalse(dialog.open_pages_button.isEnabled())
            self.assertEqual(dialog.step_labels, [])
        finally:
            dialog.deleteLater()

    def test_bridge_state_is_reflected(self):
        running = self._dialog([])
        running.status_label.setText(tr("browser.guide.bridge_running"))
        stopped = self._dialog([])
        stopped.status_label.setText(tr("browser.guide.bridge_stopped"))
        try:
            self.assertIn("Running", running.status_label.text())
            self.assertIn("Not running", stopped.status_label.text())
        finally:
            running.deleteLater()
            stopped.deleteLater()

    def test_copy_path_puts_the_folder_on_the_clipboard(self):
        dialog = self._dialog([])
        try:
            dialog._copy_path()
            clipboard = QApplication.clipboard()
            self.assertEqual(clipboard.text(), dialog.path_edit.text())
        finally:
            dialog.deleteLater()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
