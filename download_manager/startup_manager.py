from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


class WindowsStartupManager:
    """Manage Aurelia's per-user GUI startup entry on Windows."""

    RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
    VALUE_NAME = "AureliaDownloadManager"

    @property
    def can_enable(self) -> bool:
        return os.name == "nt" and bool(getattr(sys, "frozen", False))

    def command(self) -> str | None:
        if not self.can_enable:
            return None
        executable = Path(sys.executable).resolve()
        return f'"{executable}" --minimized'

    def is_enabled(self) -> bool:
        if os.name != "nt":
            return False
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.RUN_KEY) as key:
                value, _ = winreg.QueryValueEx(key, self.VALUE_NAME)
            return bool(str(value).strip())
        except FileNotFoundError:
            return False
        except OSError as exc:
            logger.warning("Could not read the Aurelia startup entry: %s", exc)
            return False

    def enable(self) -> bool:
        command = self.command()
        if command is None:
            return False
        try:
            import winreg

            with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER, self.RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.SetValueEx(key, self.VALUE_NAME, 0, winreg.REG_SZ, command)
            return True
        except (ImportError, OSError) as exc:
            logger.warning("Could not enable Aurelia GUI startup: %s", exc)
            return False

    def disable(self) -> bool:
        if os.name != "nt":
            return True
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, self.RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, self.VALUE_NAME)
            return True
        except FileNotFoundError:
            return True
        except (ImportError, OSError) as exc:
            logger.warning("Could not disable Aurelia GUI startup: %s", exc)
            return False
