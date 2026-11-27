from __future__ import annotations

import sys
import types
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from download_manager.startup_manager import WindowsStartupManager


class _FakeRegistry:
    HKEY_CURRENT_USER = object()
    KEY_SET_VALUE = 2
    REG_SZ = 1

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def CreateKeyEx(self, *_args):
        return self

    def OpenKey(self, *_args):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> None:
        return None

    def SetValueEx(self, _key, name, _reserved, _kind, value) -> None:
        self.values[name] = value

    def QueryValueEx(self, _key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name], self.REG_SZ

    def DeleteValue(self, _key, name) -> None:
        if name not in self.values:
            raise FileNotFoundError(name)
        del self.values[name]


class WindowsStartupManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.registry = _FakeRegistry()
        self.winreg_module = types.ModuleType("winreg")
        for name in (
            "HKEY_CURRENT_USER",
            "KEY_SET_VALUE",
            "REG_SZ",
            "CreateKeyEx",
            "OpenKey",
            "SetValueEx",
            "QueryValueEx",
            "DeleteValue",
        ):
            setattr(self.winreg_module, name, getattr(self.registry, name))

    def _platform_patches(self, frozen: bool, executable: str) -> ExitStack:
        stack = ExitStack()
        stack.enter_context(patch("download_manager.startup_manager.os.name", "nt"))
        stack.enter_context(patch.object(sys, "frozen", frozen, create=True))
        stack.enter_context(patch.object(sys, "executable", executable))
        stack.enter_context(patch.dict(sys.modules, {"winreg": self.winreg_module}))
        return stack

    def test_enable_writes_exact_quoted_minimized_run_value(self) -> None:
        executable = r"C:\Program Files\Aurelia\AureliaDownloadManager.exe"
        with self._platform_patches(True, executable):
            manager = WindowsStartupManager()
            self.assertTrue(manager.enable())
            self.assertTrue(manager.is_enabled())

        self.assertEqual(
            self.registry.values["AureliaDownloadManager"],
            f'"{Path(executable).resolve()}" --minimized',
        )

    def test_source_mode_never_registers_python(self) -> None:
        with self._platform_patches(False, sys.executable):
            manager = WindowsStartupManager()
            self.assertFalse(manager.can_enable)
            self.assertFalse(manager.enable())

        self.assertEqual(self.registry.values, {})

    def test_disable_removes_only_the_application_value(self) -> None:
        self.registry.values.update(
            {
                "AureliaDownloadManager": '"C:\\Aurelia\\AureliaDownloadManager.exe" --minimized',
                "OtherApp": '"C:\\Other\\Other.exe"',
            }
        )
        with self._platform_patches(False, sys.executable):
            self.assertTrue(WindowsStartupManager().disable())

        self.assertEqual(self.registry.values, {"OtherApp": '"C:\\Other\\Other.exe"'})
