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
import os
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


def _python_executable() -> str:
    """Return the Python interpreter path, handling frozen (PyInstaller) builds."""
    return sys.executable


def browser_service_command() -> list[str]:
    """Return the command list to launch the background browser service."""
    if os.name == "nt" and getattr(sys, "frozen", False):
        service_exe = Path(sys.executable).resolve().with_name("AureliaBrowserService.exe")
        return [str(service_exe)]
    return [_python_executable(), "-m", "download_manager.browser_service"]


def _schtasks_not_found(exc: subprocess.CalledProcessError) -> bool:
    """Return ``True`` when schtasks failed only because the task is absent.

    ``schtasks /Delete`` exits non-zero when nothing is registered, which must
    not be reported as a failure for an operation that is already satisfied.
    """
    output = (exc.stderr or b"") + (exc.stdout or b"")
    if isinstance(output, bytes):
        text = output.decode("utf-8", "ignore")
    else:  # pragma: no cover - defensive
        text = str(output)
    lowered = text.lower()
    return "cannot find" in lowered or "not found" in lowered or "no tasks" in lowered


class AutoStartManager:
    """Manages OS-level auto-start registration for the background service.

    On Windows, registers a per-user ``HKCU\\...\\Run`` value, which needs no
    elevation, and falls back to Task Scheduler if that is unavailable.
    On macOS, creates a LaunchAgent plist.  On Linux, writes a ``.desktop``
    file to the XDG autostart directory.

    The registered command always targets the background browser service
    (``download_manager.browser_service``) so the local HTTP bridge is
    available immediately after boot without a GUI window.
    """

    APP_NAME = "aurelia_download_manager"
    DISPLAY_NAME = "Aurelia Download Manager"
    TASK_NAME = "AureliaDownloadManager"

    def __init__(self, app_name: str | None = None):
        self.app_name = app_name or self.APP_NAME

    def is_enabled(self) -> bool:
        """Check whether auto-start is currently registered."""
        if os.name == "nt":
            return self._windows_is_enabled()
        if sys.platform == "darwin":
            return self._macos_is_enabled()
        return self._linux_is_enabled()

    def enable(self) -> bool:
        """Register auto-start.  Returns ``True`` on success."""
        if os.name == "nt":
            return self._windows_enable()
        if sys.platform == "darwin":
            return self._macos_enable()
        return self._linux_enable()

    def disable(self) -> bool:
        """Unregister auto-start.  Returns ``True`` on success."""
        if os.name == "nt":
            return self._windows_disable()
        if sys.platform == "darwin":
            return self._macos_disable()
        return self._linux_disable()

    def _command_args(self) -> list[str]:
        return browser_service_command()

    # ------------------------------------------------------------------
    # Windows
    #
    # The per-user Run key is used first because it needs no elevation.
    # Task Scheduler (schtasks) requires administrative rights, so it only
    # serves as a fallback; a standard user could never register a task.
    # ------------------------------------------------------------------

    RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

    def _windows_enable(self) -> bool:
        if self._windows_enable_run_key():
            return True
        logger.info("Falling back to Task Scheduler for auto-start")
        return self._windows_enable_schtasks()

    def _windows_enable_run_key(self) -> bool:
        try:
            import winreg
        except ImportError:  # pragma: no cover - not Windows
            return False
        try:
            with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER, self.RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.SetValueEx(key, self.APP_NAME, 0, winreg.REG_SZ, self._command_string())
            logger.info("Auto-start enabled via HKCU Run key: %s", self.APP_NAME)
            return True
        except OSError as exc:
            logger.warning("Could not write the HKCU Run key: %s", exc)
            return False

    def _windows_enable_schtasks(self) -> bool:
        cmd_str = self._command_string()
        try:
            subprocess.run(
                [
                    "schtasks",
                    "/Create",
                    "/TN",
                    self.TASK_NAME,
                    "/SC",
                    "ONLOGON",
                    "/TR",
                    cmd_str,
                    "/RL",
                    "LIMITED",
                    "/F",
                ],
                capture_output=True,
                check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            logger.info("Auto-start enabled via Task Scheduler: %s", self.TASK_NAME)
            return True
        except (subprocess.CalledProcessError, OSError) as exc:
            logger.error("Failed to enable auto-start on Windows: %s", exc)
            return False

    def _command_string(self) -> str:
        """Quote each argument so paths containing spaces survive."""
        return " ".join(f'"{arg}"' for arg in self._command_args())

    def _windows_disable(self) -> bool:
        # Removing something that is not registered is a success, not a failure.
        disabled = self._windows_disable_run_key()
        disabled = self._windows_disable_schtasks() or disabled
        return disabled

    def _windows_disable_run_key(self) -> bool:
        try:
            import winreg
        except ImportError:  # pragma: no cover - not Windows
            return True
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, self.RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, self.APP_NAME)
            logger.info("Auto-start disabled: %s", self.APP_NAME)
            return True
        except FileNotFoundError:
            return True  # nothing registered
        except OSError as exc:
            logger.warning("Could not remove the HKCU Run value: %s", exc)
            return False

    def _windows_disable_schtasks(self) -> bool:
        try:
            subprocess.run(
                ["schtasks", "/Delete", "/TN", self.TASK_NAME, "/F"],
                capture_output=True,
                check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            logger.info("Auto-start disabled: %s", self.TASK_NAME)
            return True
        except subprocess.CalledProcessError as exc:
            if _schtasks_not_found(exc):
                return True  # nothing registered
            logger.error("Failed to disable auto-start on Windows: %s", exc)
            return False
        except OSError as exc:
            logger.error("Failed to disable auto-start on Windows: %s", exc)
            return False

    def _windows_is_enabled(self) -> bool:
        if self._windows_run_key_present():
            return True
        try:
            result = subprocess.run(
                ["schtasks", "/Query", "/TN", self.TASK_NAME],
                capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return result.returncode == 0
        except OSError:
            return False

    def _windows_run_key_present(self) -> bool:
        try:
            import winreg
        except ImportError:  # pragma: no cover - not Windows
            return False
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.RUN_KEY) as key:
                winreg.QueryValueEx(key, self.APP_NAME)
            return True
        except FileNotFoundError:
            return False
        except OSError:
            return False

    # ------------------------------------------------------------------
    # macOS — LaunchAgent
    # ------------------------------------------------------------------

    def _macos_plist_path(self) -> Path:
        return Path.home() / "Library" / "LaunchAgents" / f"{self.app_name}.plist"

    def _macos_enable(self) -> bool:
        action = self._command_args()
        plist_path = self._macos_plist_path()
        plist_path.parent.mkdir(parents=True, exist_ok=True)
        program = action[0]
        args_xml = "".join(f"<string>{arg}</string>" for arg in action[1:])
        plist_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>{self.app_name}</string>
  <key>ProgramArguments</key>
  <array>
    <string>{program}</string>
    {args_xml}
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
</dict>
</plist>
"""
        plist_path.write_text(plist_content, encoding="utf-8")
        subprocess.run(["launchctl", "load", str(plist_path)], capture_output=True)
        logger.info("Auto-start enabled via LaunchAgent: %s", plist_path)
        return True

    def _macos_disable(self) -> bool:
        plist_path = self._macos_plist_path()
        subprocess.run(["launchctl", "unload", str(plist_path)], capture_output=True)
        plist_path.unlink(missing_ok=True)
        logger.info("Auto-start disabled: %s", plist_path)
        return True

    def _macos_is_enabled(self) -> bool:
        return self._macos_plist_path().exists()

    # ------------------------------------------------------------------
    # Linux — XDG autostart
    # ------------------------------------------------------------------

    def _linux_autostart_dir(self) -> Path:
        xdg = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        return Path(xdg) / "autostart"

    def _linux_desktop_path(self) -> Path:
        return self._linux_autostart_dir() / f"{self.app_name}.desktop"

    def _linux_enable(self) -> bool:
        action = self._command_args()
        autostart_dir = self._linux_autostart_dir()
        autostart_dir.mkdir(parents=True, exist_ok=True)
        desktop_file = self._linux_desktop_path()
        exe = " ".join(f'"{arg}"' for arg in action)
        content = f"""[Desktop Entry]
Type=Application
Name={self.DISPLAY_NAME}
Exec={exe}
Hidden=false
NoDisplay=false
X-GNOME-Autostart-enabled=true
"""
        desktop_file.write_text(content, encoding="utf-8")
        logger.info("Auto-start enabled via .desktop: %s", desktop_file)
        return True

    def _linux_disable(self) -> bool:
        desktop_file = self._linux_desktop_path()
        desktop_file.unlink(missing_ok=True)
        logger.info("Auto-start disabled: %s", desktop_file)
        return True

    def _linux_is_enabled(self) -> bool:
        return self._linux_desktop_path().exists()


def enable_auto_start(app_name: str | None = None) -> bool:
    """Convenience wrapper to enable auto-start."""
    return AutoStartManager(app_name).enable()


def disable_auto_start(app_name: str | None = None) -> bool:
    """Convenience wrapper to disable auto-start."""
    return AutoStartManager(app_name).disable()


def is_auto_start_enabled(app_name: str | None = None) -> bool:
    """Convenience wrapper to check auto-start status."""
    return AutoStartManager(app_name).is_enabled()
