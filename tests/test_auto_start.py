from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from download_manager import browser_setup
from download_manager.auto_start import (
    AutoStartManager,
    _schtasks_not_found,
    disable_auto_start,
    enable_auto_start,
)


class AutoStartManagerTests(unittest.TestCase):
    def setUp(self):
        self.manager = AutoStartManager(app_name="test_autostart_app")
        self.manager.TASK_NAME = "TestAureliaDownloadManager"

    @unittest.skipUnless(os.name == "nt", "Windows console creation flags are platform-specific")
    def test_background_bridge_is_spawned_without_a_console(self):
        with (
            patch.object(browser_setup, "bridge_is_running", return_value=False),
            patch.object(browser_setup, "_bridge_process", None),
            patch.object(browser_setup.subprocess, "Popen") as popen,
        ):
            browser_setup.start_background_bridge()

        flags = popen.call_args.kwargs["creationflags"]
        self.assertTrue(flags & subprocess.CREATE_NO_WINDOW)
        self.assertFalse(flags & subprocess.DETACHED_PROCESS)

    def test_running_bridge_process_is_not_spawned_twice(self):
        with (
            patch.object(browser_setup, "bridge_is_running", return_value=False),
            patch.object(browser_setup, "_bridge_process", None),
            patch.object(browser_setup.subprocess, "Popen") as popen,
        ):
            popen.return_value.poll.return_value = None
            browser_setup.start_background_bridge()
            browser_setup.start_background_bridge()

        popen.assert_called_once()

    # --- _service_command ---

    def test_service_command_uses_python_module(self):
        cmd = self.manager._command_args()
        self.assertEqual(cmd[0], sys.executable)
        self.assertEqual(cmd[1], "-m")
        self.assertEqual(cmd[2], "download_manager.browser_service")

    def test_frozen_windows_service_command_uses_sibling_executable(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            app_exe = Path(tmpdir) / "Aurelia.exe"
            service_exe = Path(tmpdir) / "AureliaBrowserService.exe"
            app_exe.touch()
            service_exe.touch()
            with (
                patch("download_manager.auto_start.os.name", "nt"),
                patch("download_manager.auto_start.sys.frozen", True, create=True),
                patch("download_manager.auto_start.sys.executable", str(app_exe)),
            ):
                self.assertEqual(self.manager._command_args(), [str(service_exe)])

    # --- Linux (called directly, no platform patching needed) ---

    def test_linux_enable_creates_desktop_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": tmpdir}):
                self.assertTrue(self.manager._linux_enable())
                desktop = self.manager._linux_desktop_path()
                self.assertTrue(desktop.exists())
                content = desktop.read_text()
                self.assertIn("Type=Application", content)
                self.assertIn("Aurelia Download Manager", content)

    def test_linux_disable_removes_desktop_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": tmpdir}):
                self.manager._linux_enable()
                self.assertTrue(self.manager._linux_desktop_path().exists())
                self.assertTrue(self.manager._linux_disable())
                self.assertFalse(self.manager._linux_desktop_path().exists())

    def test_linux_is_enabled(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": tmpdir}):
                self.assertFalse(self.manager._linux_is_enabled())
                self.manager._linux_enable()
                self.assertTrue(self.manager._linux_is_enabled())

    # --- macOS (called directly with mocked Path.home) ---

    def test_macos_enable_creates_plist(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                patch.object(Path, "home", return_value=Path(tmpdir)),
                patch("download_manager.auto_start.subprocess.run") as mock_run,
            ):
                self.assertTrue(self.manager._macos_enable())
                plist_path = self.manager._macos_plist_path()
                self.assertTrue(plist_path.exists())
                content = plist_path.read_text()
                self.assertIn("Label", content)
                self.assertIn("ProgramArguments", content)
                self.assertIn("RunAtLoad", content)
                mock_run.assert_called()

    def test_macos_disable_removes_plist(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                patch.object(Path, "home", return_value=Path(tmpdir)),
                patch("download_manager.auto_start.subprocess.run"),
            ):
                self.manager._macos_enable()
                self.assertTrue(self.manager._macos_plist_path().exists())
                self.manager._macos_disable()
                self.assertFalse(self.manager._macos_plist_path().exists())

    def test_macos_is_enabled(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                patch.object(Path, "home", return_value=Path(tmpdir)),
                patch("download_manager.auto_start.subprocess.run"),
            ):
                self.assertFalse(self.manager._macos_is_enabled())
                self.manager._macos_enable()
                self.assertTrue(self.manager._macos_is_enabled())

    # --- Windows ---
    #
    # The registry is mocked out so these tests never modify the real machine.
    # The Run key is tried first because it needs no elevation; schtasks is
    # only a fallback.

    @patch("download_manager.auto_start.os.name", "nt")
    def test_windows_enable_prefers_run_key_over_schtasks(self):
        with (
            patch.object(self.manager, "_windows_enable_run_key", return_value=True) as run_key,
            patch("download_manager.auto_start.subprocess.run") as mock_run,
        ):
            self.assertTrue(self.manager._windows_enable())
        run_key.assert_called_once()
        mock_run.assert_not_called()

    @patch("download_manager.auto_start.os.name", "nt")
    def test_windows_enable_falls_back_to_schtasks(self):
        mock_result = MagicMock()
        mock_result.returncode = 0
        with (
            patch.object(self.manager, "_windows_enable_run_key", return_value=False),
            patch(
                "download_manager.auto_start.subprocess.run", return_value=mock_result
            ) as mock_run,
        ):
            self.assertTrue(self.manager._windows_enable())
            cmd_args = mock_run.call_args[0][0]
            self.assertIn("schtasks", cmd_args)
            self.assertIn("/Create", cmd_args)

    @patch("download_manager.auto_start.os.name", "nt")
    def test_windows_enable_returns_false_when_both_mechanisms_fail(self):
        with (
            patch.object(self.manager, "_windows_enable_run_key", return_value=False),
            patch(
                "download_manager.auto_start.subprocess.run",
                side_effect=OSError("schtasks not found"),
            ),
        ):
            self.assertFalse(self.manager._windows_enable())

    @patch("download_manager.auto_start.os.name", "nt")
    def test_windows_command_string_quotes_each_argument(self):
        command = self.manager._command_string()
        self.assertIn('"-m"', command)
        for arg in self.manager._command_args():
            self.assertIn(f'"{arg}"', command)

    @patch("download_manager.auto_start.os.name", "nt")
    def test_windows_disable_is_idempotent_when_nothing_registered(self):
        with (
            patch.object(self.manager, "_windows_disable_run_key", return_value=True),
            patch(
                "download_manager.auto_start.subprocess.run",
                side_effect=subprocess.CalledProcessError(
                    returncode=1, cmd="schtasks", stderr=b"ERROR: The system cannot find the file."
                ),
            ),
        ):
            self.assertTrue(self.manager._windows_disable())

    @patch("download_manager.auto_start.os.name", "nt")
    def test_windows_disable_removes_run_key_value(self):
        with (
            patch.object(self.manager, "_windows_disable_schtasks", return_value=True),
            patch.object(self.manager, "_windows_disable_run_key", return_value=True) as run_key,
        ):
            self.assertTrue(self.manager._windows_disable())
        run_key.assert_called_once()

    @patch("download_manager.auto_start.os.name", "nt")
    def test_windows_is_enabled_from_run_key(self):
        with (
            patch.object(self.manager, "_windows_run_key_present", return_value=True),
            patch("download_manager.auto_start.subprocess.run") as mock_run,
        ):
            self.assertTrue(self.manager._windows_is_enabled())
        mock_run.assert_not_called()

    @patch("download_manager.auto_start.os.name", "nt")
    def test_windows_is_disabled(self):
        mock_result = MagicMock()
        mock_result.returncode = 1
        with (
            patch.object(self.manager, "_windows_run_key_present", return_value=False),
            patch("download_manager.auto_start.subprocess.run", return_value=mock_result),
        ):
            self.assertFalse(self.manager._windows_is_enabled())

    @patch("download_manager.auto_start.os.name", "nt")
    def test_schtasks_not_found_detection(self):
        absent = subprocess.CalledProcessError(
            returncode=1, cmd="schtasks", stderr=b"ERROR: The system cannot find the file."
        )
        denied = subprocess.CalledProcessError(
            returncode=1, cmd="schtasks", stderr=b"ERROR: Access is denied."
        )
        self.assertTrue(_schtasks_not_found(absent))
        self.assertFalse(_schtasks_not_found(denied))

    # --- dispatch methods ---

    @patch("download_manager.auto_start.os.name", "nt")
    def test_is_enabled_windows(self):
        with patch.object(self.manager, "_windows_is_enabled", return_value=True):
            self.assertTrue(self.manager.is_enabled())

    @patch("download_manager.auto_start.os.name", "posix")
    @patch("download_manager.auto_start.sys.platform", "linux")
    def test_is_enabled_linux(self):
        with patch.object(self.manager, "_linux_is_enabled", return_value=True):
            self.assertTrue(self.manager.is_enabled())

    @patch("download_manager.auto_start.os.name", "posix")
    @patch("download_manager.auto_start.sys.platform", "darwin")
    def test_is_enabled_macos(self):
        with patch.object(self.manager, "_macos_is_enabled", return_value=True):
            self.assertTrue(self.manager.is_enabled())

    @patch("download_manager.auto_start.os.name", "nt")
    def test_enable_dispatch_windows(self):
        with patch.object(self.manager, "_windows_enable", return_value=True):
            self.assertTrue(self.manager.enable())

    @patch("download_manager.auto_start.os.name", "posix")
    @patch("download_manager.auto_start.sys.platform", "linux")
    def test_enable_dispatch_linux(self):
        with patch.object(self.manager, "_linux_enable", return_value=True):
            self.assertTrue(self.manager.enable())

    @patch("download_manager.auto_start.os.name", "posix")
    @patch("download_manager.auto_start.sys.platform", "darwin")
    def test_enable_dispatch_macos(self):
        with patch.object(self.manager, "_macos_enable", return_value=True):
            self.assertTrue(self.manager.enable())

    # --- convenience wrappers ---

    def test_enable_auto_start_wrapper(self):
        with patch.object(AutoStartManager, "enable", return_value=True):
            self.assertTrue(enable_auto_start("test_app"))

    def test_disable_auto_start_wrapper(self):
        with patch.object(AutoStartManager, "disable", return_value=True):
            self.assertTrue(disable_auto_start("test_app"))


if __name__ == "__main__":
    unittest.main()
